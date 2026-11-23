import sys

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

import asyncio
import logging
import os
import time

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentSession, ChatContext, room_io
from livekit.plugins import google, noise_cancellation, openai

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("helen")

load_dotenv()

from config_manager import DEFAULT_GOOGLE_MODEL, ConfigManager
from Helen_file_opner import Play_file
from Helen_google_search import get_current_datetime, google_search
from Helen_prompts import load_prompts
from helen_get_whether import get_weather
from memory_loop import MemoryExtractor
from memory_store import ConversationMemory

config = ConfigManager()

BASE_TOOLS = [get_weather, get_current_datetime, Play_file]
MAX_STARTUP_MEMORIES = 40


def build_tools(provider: str) -> list:
    # Gemini has Google Search grounding built in: no extra API key and no round trip through
    # our process. Other providers use the Custom Search API tool instead.
    if provider == "google":
        return BASE_TOOLS + [google.tools.GoogleSearch()]
    return BASE_TOOLS + [google_search]


class Assistant(Agent):
    def __init__(self, chat_ctx, llm_instance, instructions_text, tools=None) -> None:
        super().__init__(
            instructions=instructions_text,
            chat_ctx=chat_ctx,
            llm=llm_instance,
            tools=tools or [],
        )


def build_llm():
    """Returns (realtime_model, provider_name)."""
    llm_config = config.get_llm_config()
    provider = llm_config.get("provider", "google")
    model_name = llm_config.get("model") or DEFAULT_GOOGLE_MODEL

    if provider == "openai":
        api_key = config.get_api_key("openai")
        if not api_key:
            raise ValueError("OpenAI API key is required when using the OpenAI provider")
        voice = llm_config.get("voice") or "alloy"
        logger.info(f"Using LLM Provider: openai, Model: {model_name}, Voice: {voice}")
        return openai.realtime.RealtimeModel(model=model_name, api_key=api_key, voice=voice), "openai"

    if provider != "google":
        logger.error(f"Unsupported LLM provider: {provider}. Falling back to Google.")
        model_name = DEFAULT_GOOGLE_MODEL

    api_key = config.get_api_key("google")
    if not api_key:
        raise ValueError("Google API key is required when using the Google provider")
    voice = llm_config.get("voice") or "Puck"
    logger.info(f"Using LLM Provider: google, Model: {model_name}, Voice: {voice}")
    return google.realtime.RealtimeModel(model=model_name, api_key=api_key, voice=voice), "google"


async def init_memory(user_id: str) -> tuple[ConversationMemory, str]:
    # Mem0's client validates the API key with a *blocking* HTTP call in its constructor,
    # so build it in a worker thread to keep the event loop free.
    memory = await asyncio.to_thread(ConversationMemory, user_id, config.get_mem0_key())
    return memory, await load_memory_context(memory)


async def load_memory_context(memory: ConversationMemory) -> str:
    if not memory.enabled:
        return "\n(Memory system disabled - stateless mode.)"
    memories = await memory.load_recent(limit=MAX_STARTUP_MEMORIES)
    if not memories:
        return "\n(No previous history found.)"
    return "\n\nKNOWN USER HISTORY:\n" + "\n".join(f"- {m}" for m in memories)


async def entrypoint(ctx: agents.JobContext):
    started = time.perf_counter()
    config.load_config()

    user_id = config.get_user_id()
    full_name = config.get_full_name()

    # Prompts (date/location/weather) and memories are independent -> fetch them concurrently.
    (instructions_prompt, reply_prompt), (memory, memory_str) = await asyncio.gather(
        load_prompts(), init_memory(user_id)
    )
    logger.info(f"Startup context ready in {time.perf_counter() - started:.2f}s (user_id={user_id})")

    initial_ctx = ChatContext()
    initial_ctx.add_message(
        role="assistant",
        content=f"The user's spoken name is {full_name}.{memory_str}",
    )

    session = AgentSession()

    extractor = MemoryExtractor(memory)
    extractor.attach(session)
    ctx.add_shutdown_callback(extractor.aclose)

    llm_instance, provider = build_llm()

    await session.start(
        room=ctx.room,
        agent=Assistant(
            chat_ctx=initial_ctx,
            llm_instance=llm_instance,
            instructions_text=instructions_prompt,
            tools=build_tools(provider),
        ),
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(noise_cancellation=noise_cancellation.BVC()),
        ),
    )

    await session.generate_reply(instructions=reply_prompt)


def wait_for_config() -> None:
    """Blocks until the browser setup has written LiveKit credentials, then exports keys as env vars."""
    print("Agent starting... checking for configuration...")
    while True:
        config.load_config()
        lk_url = config.get_api_key("livekit_url")
        lk_key = config.get_api_key("livekit_key")
        lk_secret = config.get_api_key("livekit_secret")
        if lk_url and lk_key and lk_secret:
            break
        print("Waiting for Setup to be completed in browser... (checking again in 2s)")
        time.sleep(2)

    print(f"Configuration found! Connecting to {lk_url}...")
    print(f"ACTIVE USER PROFILE: ID=[{config.get_user_id()}] NAME=[{config.get_full_name()}]")

    os.environ["LIVEKIT_URL"] = lk_url
    os.environ["LIVEKIT_API_KEY"] = lk_key
    os.environ["LIVEKIT_API_SECRET"] = lk_secret

    for service, env_name in (("google", "GOOGLE_API_KEY"), ("openai", "OPENAI_API_KEY"), ("mem0", "MEM0_API_KEY")):
        value = config.get_api_key(service)
        if value:
            os.environ[env_name] = value
    if not config.get_mem0_key():
        print("WARNING: Mem0 key not found - memory system will be disabled")


if __name__ == "__main__":
    wait_for_config()
    agents.cli.run_app(agents.WorkerOptions(entrypoint_fnc=entrypoint))
