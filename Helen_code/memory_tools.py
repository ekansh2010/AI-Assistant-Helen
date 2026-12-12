"""
Live memory tools. Startup only loads recent memories into context; these let Helen
look up older memories mid-conversation and save a fact the moment the user asks.
"""
import logging

from livekit.agents import function_tool

from memory_store import ConversationMemory

logger = logging.getLogger(__name__)


def build_memory_tools(memory: ConversationMemory) -> list:
    @function_tool
    async def remember_fact(fact: str) -> str:
        """Save a lasting fact about the user, e.g. when they say "remember that..." or share a
        preference, a name, a date or a goal they will want you to know next time.

        Args:
            fact: The fact in one short third-person sentence, e.g. "Ekansh's exam is on 12 December".
        """
        ok = await memory.remember(fact)
        logger.info(f"remember_fact({fact!r}) -> {ok}")
        return "Saved to long-term memory." if ok else "Could not save that right now."

    @function_tool
    async def recall_memory(query: str) -> str:
        """Search long-term memory about the user and past conversations. Use it when the user asks
        what you remember, refers to something from before, or when a personal detail would help.

        Args:
            query: What to look for, e.g. "exam date" or "favourite music".
        """
        results = await memory.search(query, limit=5)
        logger.info(f"recall_memory({query!r}) -> {len(results)} result(s)")
        if not results:
            return "Nothing in memory matches that."
        return "\n".join(f"- {r}" for r in results)

    return [remember_fact, recall_memory]
