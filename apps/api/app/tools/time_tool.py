# app/tools/time_tool.py
"""Demo tool — returns current time. Proves the tool-calling loop end-to-end:
LLM decides to call it, LangGraph executes, result is fed back, LLM produces
a final answer that references the tool output."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.tools import tool


@tool
def get_current_time(timezone_name: str = "UTC") -> str:
    """Get the current time in the given IANA timezone.

    Use this when the user asks about the current time, date, or day of week.
    Common timezones: "UTC", "Asia/Shanghai", "Asia/Tokyo", "America/New_York",
    "Europe/London". Defaults to UTC.
    """
    try:
        tz = timezone.utc if timezone_name == "UTC" else ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return f"unknown timezone: {timezone_name!r} (try IANA name like 'Asia/Shanghai')"
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S %Z")
