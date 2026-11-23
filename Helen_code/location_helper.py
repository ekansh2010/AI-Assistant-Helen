import asyncio
import logging
from typing import Any, Dict, Optional

import aiohttp

logger = logging.getLogger(__name__)

_DEFAULT = {"city": "Unknown", "timezone": "UTC"}
_cache: Optional[Dict[str, str]] = None
_lock: Optional[asyncio.Lock] = None


async def fetch_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: float = 5) -> Optional[Any]:
    """Non-blocking GET that returns parsed JSON, or None on any failure."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as http:
            async with http.get(url, params=params) as resp:
                if resp.status != 200:
                    logger.error(f"GET {url} failed with status {resp.status}")
                    return None
                return await resp.json(content_type=None)
    except Exception as e:
        logger.error(f"GET {url} failed: {e}")
        return None


async def get_location_data() -> Dict[str, str]:
    """Returns {"city", "timezone"} for this machine, resolved once per process via ipinfo.io."""
    global _cache, _lock
    if _cache is not None:
        return _cache
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        if _cache is None:
            data = await fetch_json("https://ipinfo.io/json", timeout=4)
            if data:
                _cache = {
                    "city": data.get("city") or _DEFAULT["city"],
                    "timezone": data.get("timezone") or _DEFAULT["timezone"],
                }
                logger.info(f"Location resolved and cached: {_cache}")
            else:
                _cache = dict(_DEFAULT)
    return _cache
