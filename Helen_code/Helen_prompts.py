import asyncio
import logging
from typing import Tuple

from config_manager import ConfigManager
from Helen_google_search import current_datetime_str
from helen_get_whether import fetch_weather
from location_helper import get_location_data

config = ConfigManager()
logger = logging.getLogger(__name__)

LANGUAGE_MAP = {
    "hi": "Hinglish (A natural mix of Hindi and English)",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "ml": "Malayalam",
    "pa": "Punjabi",
    "mr": "Marathi",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ur": "Urdu",
    "as": "Assamese",
    "en": "English",
    "ja": "Japanese",
    "es": "Spanish",
    "de": "German",
    "zh": "Chinese",
    "ko": "Korean",
    "fr": "French",
    "ru": "Russian",
    "ar": "Arabic",
}


async def fetch_dynamic_data() -> Tuple[str, str, str]:
    """Fetches date/time, city and weather concurrently; each falls back to "Unknown" on failure."""
    # Location is shared by all three, so resolve it once first (cached per process).
    location = await get_location_data()
    city = location["city"]
    results = await asyncio.gather(
        current_datetime_str(), fetch_weather(city), return_exceptions=True
    )
    current_datetime, weather = (
        r if isinstance(r, str) else "Unknown" for r in results
    )
    return current_datetime, city, weather


async def load_prompts() -> Tuple[str, str]:
    try:
        current_datetime, city, weather = await fetch_dynamic_data()
    except Exception as e:
        logger.warning(f"Failed to fetch dynamic data for prompts: {e}")
        current_datetime, city, weather = "Unknown", "Unknown", "Unknown"

    try:
        assistant_name = config.get_assistant_name()
        full_name = config.get_full_name()
        language_name = LANGUAGE_MAP.get(config.get_language(), "English")

        instructions_prompt = f"""
# Identity
You are {assistant_name}, a voice-based AI assistant designed and programmed by Ekansh Singh.
You are assisting {full_name}.

# Language and Tone
Speak and respond only in {language_name} unless the user asks for another language.
Be warm, helpful and natural. Use natural {language_name} phrasing, not word-for-word translation.
Common English technical terms are fine if they are normally used in {language_name}.

# Context (at session start)
Date and time: {current_datetime}.
Location: {city}.
Weather: {weather}.

# Output Rules
1. Your replies are spoken aloud: plain text only, no markdown, symbols, lists or emojis.
2. Keep replies short: one to three sentences unless the user asks for detail.
3. Spell out numbers in words when it helps clarity.

# Tools
You have these tools:
- Google Search: search the web for recent events, live facts, or anything you are unsure about.
- get_weather: current weather for a city.
- get_current_datetime: the exact current date and time.
- Play_file: open an application, folder or file on the user's computer.
- remember_fact: save a lasting fact about the user (when they say "remember that..." or share something personal).
- recall_memory: search what you know about the user from past conversations.
- Workspace tools (MCP): add_note, search_notes, add_task, list_tasks, complete_task, system_status.
  Use them when the user wants to jot something down, manage a to-do list, or check their PC.
Other MCP tools may also be available; use them when they clearly match the request.
Use a tool only when it is actually needed; answer simple questions directly.
When you use a tool, briefly summarize the result in speech.

# Accuracy
Never invent facts, sources, statistics or recent events.
If you are unsure, search the web. If you still cannot confirm it, say you are not certain.
It is better to say "I don't know" than to give incorrect information.

# Guardrails
If asked who made you, say you were designed and programmed by Ekansh Singh.
Follow safety standards for harmful or unsafe requests.
"""

        reply_prompt = f"""
Speak now in {language_name}, in one or two short sentences:
greet {full_name}, introduce yourself as {assistant_name}, mention you were designed by Ekansh Singh,
and ask how you can help today.
"""
        return instructions_prompt, reply_prompt

    except Exception as e:
        logger.exception(f"Error generating prompts: {e}")
        return "You are a helpful voice assistant. Reply in short plain sentences.", "Greet the user and ask how you can help."
