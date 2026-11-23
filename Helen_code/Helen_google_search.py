import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from livekit.agents import function_tool

from config_manager import ConfigManager
from location_helper import fetch_json, get_location_data

config = ConfigManager()
logger = logging.getLogger(__name__)


@function_tool
async def google_search(query: str) -> str:
    """
    Searches the web with Google and returns the top 3 results (title and summary).

    Use this for recent events, live facts, or anything you are not certain about.

    Args:
        query: What to search for.
    """
    logger.info(f"Google search: {query}")

    api_key = config.get_api_key("google_search") or os.getenv("GOOGLE_SEARCH_API_KEY")
    search_engine_id = config.get_api_key("search_engine_id") or os.getenv("SEARCH_ENGINE_ID")
    if not api_key or not search_engine_id:
        return "Web search is not configured (missing Google Search API key or Search Engine ID)."

    data = await fetch_json(
        "https://www.googleapis.com/customsearch/v1",
        params={"key": api_key, "cx": search_engine_id, "q": query, "num": 3},
        timeout=8,
    )
    if data is None:
        return "The web search failed. Please try again later."

    results = data.get("items", [])
    if not results:
        return "No results found."

    lines = []
    for i, item in enumerate(results, start=1):
        title = item.get("title", "No title")
        snippet = item.get("snippet", "").strip()
        lines.append(f"{i}. {title}. {snippet}")
    return "Top results:\n" + "\n".join(lines)


async def current_datetime_str() -> str:
    """Current date and time in the user's detected timezone (falls back to system time)."""
    tz_str = (await get_location_data())["timezone"]
    try:
        now = datetime.now(ZoneInfo(tz_str))
    except Exception as e:
        logger.warning(f"Invalid timezone {tz_str!r}, using system time: {e}")
        now = datetime.now()
    return now.strftime("%A, %d %B %Y, %I:%M %p")  # e.g. Thursday, 31 July 2025, 04:22 PM


@function_tool
async def get_current_datetime() -> str:
    """
    Returns the current date and time.

    Use this tool when the user asks for the current time, date, or what day it is.
    """
    return await current_datetime_str()
