import logging
import os
import time
from typing import Dict, Tuple

from livekit.agents import function_tool

from config_manager import ConfigManager
from location_helper import fetch_json, get_location_data

config = ConfigManager()
logger = logging.getLogger(__name__)

_WEATHER_TTL_SECONDS = 600
_weather_cache: Dict[str, Tuple[float, str]] = {}


async def fetch_weather(city: str = "") -> str:
    """Plain coroutine (usable outside the LLM) that returns a short weather summary."""
    api_key = config.get_api_key("openweather") or os.getenv("OPENWEATHER_API_KEY")
    if not api_key:
        logger.error("OpenWeather API key missing.")
        return "Weather is unavailable because the OpenWeather API key is not configured."

    if not city:
        city = (await get_location_data())["city"]
    if not city or city == "Unknown":
        return "Weather is unavailable because the current city could not be detected."

    key = city.strip().lower()
    cached = _weather_cache.get(key)
    if cached and time.monotonic() - cached[0] < _WEATHER_TTL_SECONDS:
        return cached[1]

    logger.info(f"Fetching weather for {city}")
    data = await fetch_json(
        "https://api.openweathermap.org/data/2.5/weather",
        params={"q": city, "appid": api_key, "units": "metric"},
    )
    if not data:
        return f"Could not fetch weather for {city}. Check the city name or try again later."

    try:
        result = (
            f"Weather in {city}: {data['weather'][0]['description']}, "
            f"{round(data['main']['temp'])} degrees Celsius, "
            f"humidity {data['main']['humidity']} percent, "
            f"wind {data['wind']['speed']} meters per second."
        )
    except (KeyError, IndexError, TypeError) as e:
        logger.error(f"Unexpected OpenWeather response: {e}")
        return f"Could not read the weather data for {city}."

    _weather_cache[key] = (time.monotonic(), result)
    return result


@function_tool
async def get_weather(city: str = "") -> str:
    """
    Gives current weather information for a given city.

    Use this tool when the user asks about weather, rain, temperature, humidity, or wind.
    If no city is given, the user's current city is detected automatically.

    Args:
        city: City name, e.g. "Delhi". Leave empty for the user's current location.
    """
    return await fetch_weather(city)
