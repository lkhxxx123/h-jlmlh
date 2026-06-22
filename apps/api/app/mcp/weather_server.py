# app/mcp/weather_server.py
"""Standalone MCP server exposing weather tools.

Run via `python -m app.mcp.weather_server`. The langchain-mcp-adapters
client in app/mcp/loader.py spawns this as a stdio subprocess when the
API starts up and pulls its tools into the agent's tool list.

Uses Open-Meteo (free, no API key) for both geocoding and weather data
so we don't need to manage credentials for a demo."""
from mcp.server.fastmcp import FastMCP
import httpx

mcp = FastMCP("weather")


@mcp.tool()
async def get_weather(city: str) -> str:
    """Get the current weather for a city.

    Use when the user asks about today's weather, temperature, or conditions
    in a specific city. Returns temperature in °C and wind speed in km/h.

    Accepts English or pinyin city names. For Chinese names like
    "长沙" / "上海", pass the pinyin ("Changsha" / "Shanghai") — the
    underlying geocoder only indexes Latin-script names.

    Args:
        city: city name in English/pinyin, e.g. "Beijing", "Changsha",
            "San Francisco", "Tokyo".
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        # 1) geocode city → lat/lon. Open-Meteo's free geocoding only
        # supports Latin script; try the literal input first, then fall
        # back to `language=zh` for any CJK input that slipped through.
        results: list = []
        for params in (
            {"name": city, "count": 1, "language": "en", "format": "json"},
            {"name": city, "count": 1, "language": "zh", "format": "json"},
        ):
            geo = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search", params=params,
            )
            geo.raise_for_status()
            results = geo.json().get("results") or []
            if results:
                break
        if not results:
            return (
                f"city not found: {city!r}. Try the English/pinyin name "
                f"(e.g. 'Changsha' instead of '长沙')."
            )
        lat, lon, name, country = (
            results[0]["latitude"],
            results[0]["longitude"],
            results[0]["name"],
            results[0].get("country", ""),
        )

        # 2) fetch current weather
        wx = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": lat, "longitude": lon, "current_weather": True},
        )
        wx.raise_for_status()
        cw = wx.json()["current_weather"]
        return (
            f"{name}, {country}: {cw['temperature']}°C, wind {cw['windspeed']} km/h, "
            f"weather code {cw['weathercode']}"
        )


if __name__ == "__main__":
    mcp.run()
