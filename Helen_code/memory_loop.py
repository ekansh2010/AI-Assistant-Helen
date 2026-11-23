import asyncio
import logging
from typing import Dict, List, Optional, Set

from livekit.agents import AgentSession, ConversationItemAddedEvent

from memory_store import ConversationMemory

logger = logging.getLogger(__name__)


class MemoryExtractor:
    """
    Event-driven conversation saver.

    Instead of polling the chat history every second and sending one Mem0 request per message,
    it listens for new conversation items and saves each user/assistant exchange as one batch
    (Mem0 extracts facts far better with both sides of an exchange). Anything left in the
    buffer is flushed when the session shuts down.
    """

    def __init__(self, memory: ConversationMemory):
        self.memory = memory
        self._buffer: List[Dict[str, str]] = []
        self._pending: Set[asyncio.Task] = set()

    def attach(self, session: AgentSession) -> None:
        if not self.memory.enabled:
            logger.info("Memory disabled - conversation will not be saved.")
            return
        session.on("conversation_item_added", self._on_item_added)
        logger.info(f"MemoryExtractor listening for user_id: {self.memory.user_id}")

    def _on_item_added(self, event: ConversationItemAddedEvent) -> None:
        item = event.item
        role = getattr(item, "role", None)
        if role not in ("user", "assistant"):
            return
        text: Optional[str] = getattr(item, "text_content", None)
        if not text or not text.strip():
            return

        self._buffer.append({"role": role, "content": text.strip()})
        # An assistant reply completes an exchange -> save it in the background.
        if role == "assistant":
            self._schedule_flush()

    def _schedule_flush(self) -> None:
        if not self._buffer:
            return
        batch, self._buffer = self._buffer, []
        task = asyncio.create_task(self.memory.save_messages(batch))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def aclose(self) -> None:
        """Save any unsaved messages and wait for in-flight saves to finish."""
        self._schedule_flush()
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)
