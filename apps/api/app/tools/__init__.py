"""Tool registry. Local @tool-decorated functions + MCP tools loaded at
API startup.

Use `await get_all_tools()` from request handlers; the lifespan in
main.py caches the result into `ALL_TOOLS` once startup completes."""
from app.tools.http_fetch import http_fetch
from app.tools.knowledge_base import search_knowledge_base
from app.tools.time_tool import get_current_time
from app.tools.web_search import web_search

LOCAL_TOOLS = [
    get_current_time,
    http_fetch,
    web_search,
    search_knowledge_base,
]

# Populated by main.py lifespan on startup. Don't import at module load
# time because MCP loader needs an asyncio event loop.
ALL_TOOLS: list = list(LOCAL_TOOLS)


async def get_all_tools() -> list:
    """Return the merged LOCAL + MCP tool list.

    Cached after first call so request handlers don't re-run MCP
    connections per request.
    """
    if _mcp_loaded():
        return ALL_TOOLS
    from app.mcp.loader import load_mcp_tools
    mcp_tools = await load_mcp_tools()
    ALL_TOOLS.extend(mcp_tools)
    return ALL_TOOLS


def _mcp_loaded() -> bool:
    """Quick check: if the list has grown beyond LOCAL_TOOLS, MCP already loaded."""
    return len(ALL_TOOLS) > len(LOCAL_TOOLS)
