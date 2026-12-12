import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from mem0 import AsyncMemoryClient

from config_manager import ConfigManager

config = ConfigManager()
logger = logging.getLogger(__name__)

# Fallback store for explicit facts when no Mem0 key is configured (keeps the remember/recall tools useful).
LOCAL_MEMORY_FILE = Path(os.getenv("HELEN_DATA_DIR") or Path(__file__).parent / "data") / "local_memory.json"


def _local_read() -> Dict[str, List[Dict[str, str]]]:
    try:
        return json.loads(LOCAL_MEMORY_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _local_facts(user_id: str) -> List[str]:
    return [f["text"] for f in _local_read().get(user_id, [])]


def _local_add(user_id: str, fact: str) -> bool:
    data = _local_read()
    facts = data.setdefault(user_id, [])
    if any(f["text"].lower() == fact.lower() for f in facts):
        return True
    facts.append({"text": fact, "saved": datetime.now().isoformat(timespec="seconds")})
    LOCAL_MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_MEMORY_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


def _local_search(user_id: str, query: str, limit: int) -> List[str]:
    facts = _local_facts(user_id)
    words = {w for w in query.lower().split() if len(w) > 2}
    if not words:
        return facts[-limit:]
    scored = sorted(((sum(w in f.lower() for w in words), f) for f in facts), key=lambda x: -x[0])
    return [f for score, f in scored if score > 0][:limit]


def extract_memory_texts(response: Any) -> List[str]:
    """Normalizes Mem0 responses (dict with "results"/"memories", or a bare list) into memory strings."""
    if isinstance(response, dict):
        items = response.get("results") or response.get("memories") or []
    elif isinstance(response, list):
        items = response
    else:
        return []

    texts = []
    for item in items:
        if isinstance(item, str):
            text = item
        elif isinstance(item, dict):
            text = item.get("memory") or item.get("text") or ""
        else:
            text = str(item)
        if text and text.strip():
            texts.append(text.strip())
    return texts


class ConversationMemory:
    """Persistent user memory backed by Mem0 cloud (async). Runs in stateless mode without a key."""

    def __init__(self, user_id: str, mem0_api_key: Optional[str] = None):
        self.user_id = user_id
        api_key = mem0_api_key or config.get_mem0_key() or os.getenv("MEM0_API_KEY")
        self.client: Optional[AsyncMemoryClient] = AsyncMemoryClient(api_key=api_key) if api_key else None
        if self.client:
            logger.info(f"ConversationMemory ready for user: {user_id} (Mem0 cloud)")
        else:
            logger.warning(f"ConversationMemory in STATELESS mode for user: {user_id} (no Mem0 key)")

    @property
    def enabled(self) -> bool:
        return self.client is not None

    @property
    def _filters(self) -> Dict[str, str]:
        # Mem0 v2+ requires entity IDs inside `filters`, not as top-level kwargs.
        return {"user_id": self.user_id}

    async def load_recent(self, limit: int = 40) -> List[str]:
        """Returns up to `limit` of the user's stored memories (newest page first)."""
        if not self.client:
            return (await asyncio.to_thread(_local_facts, self.user_id))[-limit:]
        try:
            response = await self.client.get_all(filters=self._filters, page=1, page_size=limit)
            texts = extract_memory_texts(response)
            logger.info(f"Loaded {len(texts)} memories for user {self.user_id}")
            return texts[:limit]
        except Exception as e:
            logger.error(f"Error loading memories from Mem0: {e}")
            return []

    async def save_messages(self, messages: List[Dict[str, str]]) -> bool:
        """Saves a batch of {"role", "content"} messages. Returns True on success (or in stateless mode)."""
        messages = [m for m in messages if m.get("content", "").strip()]
        if not messages:
            return False
        if not self.client:
            return True
        try:
            await self.client.add(
                messages,
                filters=self._filters,
                metadata={
                    "timestamp": datetime.now().isoformat(),
                    "message_count": len(messages),
                },
            )
            logger.info(f"Saved {len(messages)} message(s) to Mem0 for user {self.user_id}")
            return True
        except Exception as e:
            logger.error(f"Error saving to Mem0: {e}")
            return False

    async def remember(self, fact: str) -> bool:
        """Stores one explicit fact ("my sister's name is Riya"). Uses Mem0, or the local file without a key."""
        fact = fact.strip()
        if not fact:
            return False
        if not self.client:
            return await asyncio.to_thread(_local_add, self.user_id, fact)
        try:
            await self.client.add(
                [{"role": "user", "content": f"Remember this about me: {fact}"}],
                filters=self._filters,
                metadata={"timestamp": datetime.now().isoformat(), "source": "remember_tool"},
            )
            return True
        except Exception as e:
            logger.error(f"Error saving fact to Mem0: {e}")
            return False

    async def search(self, query: str, limit: int = 10) -> List[str]:
        if not self.client:
            return await asyncio.to_thread(_local_search, self.user_id, query, limit)
        try:
            response = await self.client.search(query, filters=self._filters, top_k=limit)
            return extract_memory_texts(response)
        except Exception as e:
            logger.error(f"Error searching memories: {e}")
            return []

    async def clear_all(self) -> bool:
        if not self.client:
            return False
        try:
            await self.client.delete_all(user_id=self.user_id)
            logger.info(f"Cleared all memories for user {self.user_id}")
            return True
        except Exception as e:
            logger.error(f"Error clearing memories: {e}")
            return False
