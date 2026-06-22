# app/mcp/loader.py
"""Load MCP tools from external servers.

Two paths:
1. Static fallback — MCP_SERVERS dict is loaded once at lifespan start.
   Used when no DB-backed agent is in play (or the agent has no MCP
   servers attached). Keeps the original weather demo working.
2. Per-agent — for an ``AgentView`` we spawn a fresh
   MultiServerMCPClient from the view's enabled server id set. Results
   are cached in ``_agent_tools`` keyed by the server-id frozenset so
   repeated lookups don't respawn subprocesses.

Failures are logged but non-fatal: if one server is down, others still
load and the agent degrades to whatever it has.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID

from langchain_core.tools import BaseTool

from app.core.crypto import decrypt
from app.mcp.weather_server import mcp as _unused  # noqa: F401  (registers the module)
# Imported so the MCP server module is part of the app package and
# runnable as `python -m app.mcp.weather_server`.

if TYPE_CHECKING:
    from app.agents.views import AgentView

logger = logging.getLogger(__name__)


# Static list of MCP servers we want to load by default. Each one spawns
# a stdio subprocess; the adapter client manages the lifecycle.
MCP_SERVERS: dict[str, dict[str, Any]] = {
    "weather": {
        "command": "python",
        "args": ["-m", "app.mcp.weather_server"],
        "transport": "stdio",
    },
    # Future entries go here, e.g.:
    # "github": {"url": "https://api.github.com/mcp/sse", "transport": "sse"},
}


# Per-agent MCP clients cached so we don't respawn subprocesses on
# every request. Keyed by the sorted-join of enabled server ids — a
# stable fingerprint of the agent's tool set. Lazy init.
_agent_clients: dict[str, Any] = {}
_agent_tools: dict[str, list[BaseTool]] = {}
_agent_locks: dict[str, asyncio.Lock] = {}
_global_lock = asyncio.Lock()


def clear_agent_cache(
    server_ids: list[UUID] | None = None,
    agent_id: UUID | str | None = None,
) -> None:
    """Drop cached MCP tools.

    Two granularities:
    - ``server_ids`` — clear every cache entry whose key contains any
      of these ids. Use after an ``McpServer`` row is updated/deleted.
    - ``agent_id`` — legacy key path retained for tests / older callers
      that still pass a template id directly.

    When both are ``None``, the whole cache is dropped.
    """
    if server_ids is None and agent_id is None:
        keys = list(_agent_tools.keys())
    else:
        target_ids = set(str(s) for s in (server_ids or []))
        keys: list[str] = []
        if agent_id is not None:
            keys.append(str(agent_id))
        for k in list(_agent_tools.keys()):
            if any(sid in k for sid in target_ids):
                keys.append(k)
        # de-dup while preserving order
        keys = list(dict.fromkeys(keys))
    for k in keys:
        client = _agent_clients.pop(k, None)
        # MultiServerMCPClient may expose aclose(); tolerate either way.
        if client is not None and hasattr(client, "aclose"):
            try:
                asyncio.create_task(client.aclose())
            except Exception:
                pass
        _agent_tools.pop(k, None)
        _agent_locks.pop(k, None)


async def load_mcp_tools() -> list[BaseTool]:
    """Fallback path: load the static MCP_SERVERS list.

    Called once at API startup by get_all_tools(). Empty list if all
    servers fail or MCP_SERVERS is empty.
    """
    if not MCP_SERVERS:
        return []
    client = await _build_client(MCP_SERVERS)
    if client is None:
        return []
    try:
        tools = await client.get_tools()
        logger.info(f"[static MCP] Loaded {len(tools)} tool(s) from {list(MCP_SERVERS.keys())}")
        for t in tools:
            logger.info(f"  - {t.name}: {(t.description or '')[:80]}")
        return tools
    except Exception as e:
        logger.warning(f"[static MCP] Failed to load: {e}")
        return []


async def load_agent_mcp_tools(view: "AgentView | None") -> list[BaseTool]:
    """Load MCP tools for an ``AgentView``.

    Reads the view's already-enabled server ids and spawns a fresh
    MultiServerMCPClient. Cache key is the sorted join of ids — agents
    that share the same tool set hit the same cache entry (one subprocess
    pool, many consumers).

    Returns ``[]`` for a None view, an empty id set, or a disabled view.
    """
    if view is None or not view.enabled or not view.mcp_server_ids:
        return []

    key = "agent:" + "|".join(sorted(str(s) for s in view.mcp_server_ids))
    if key in _agent_tools:
        return _agent_tools[key]

    async with _global_lock:
        if key in _agent_tools:
            return _agent_tools[key]
        lock = _agent_locks.setdefault(key, asyncio.Lock())
    async with lock:
        if key in _agent_tools:
            return _agent_tools[key]

        from sqlalchemy import select

        from app.core.db import AsyncSessionLocal
        from app.models.mcp_server import McpServer

        async with AsyncSessionLocal() as session:
            servers = (await session.scalars(
                select(McpServer).where(
                    McpServer.id.in_(view.mcp_server_ids),
                    McpServer.enabled.is_(True),
                )
            )).all()

        config = _servers_to_config(servers)
        if not config:
            _agent_tools[key] = []
            return []

        client = await _build_client(config)
        if client is None:
            _agent_tools[key] = []
            return []
        try:
            tools = await client.get_tools()
            logger.info(
                f"[{view.kind} {view.id}] Loaded {len(tools)} MCP tool(s) "
                f"from {[s.name for s in servers]}"
            )
            for t in tools:
                logger.info(f"  - {t.name}: {(t.description or '')[:80]}")
            _agent_clients[key] = client
            _agent_tools[key] = tools
            return tools
        except Exception as e:
            logger.warning(
                f"[{view.kind} {view.id}] Failed to load MCP tools: {e}"
            )
            _agent_tools[key] = []
            return []


def _servers_to_config(servers) -> dict[str, dict[str, Any]]:
    """Convert McpServer rows → langchain-mcp-adapters config dict.

    Decrypts env vars per server. Skips servers with incomplete config
    (e.g. stdio transport with no command).
    """
    config: dict[str, dict[str, Any]] = {}
    for s in servers:
        if s.transport == "stdio":
            if not s.command:
                logger.warning(f"skipping stdio MCP server {s.name!r}: no command")
                continue
            env_dict = {
                e["name"]: decrypt(e["value_enc"]) or ""
                for e in (s.env_enc or [])
            }
            entry: dict[str, Any] = {
                "command": s.command,
                "args": s.args or [],
                "transport": "stdio",
            }
            if env_dict:
                entry["env"] = env_dict
        elif s.transport in ("sse", "http", "streamable_http"):
            if not s.url:
                logger.warning(f"skipping {s.transport} MCP server {s.name!r}: no url")
                continue
            # langchain-mcp-adapters uses literal "streamable_http"; our
            # schema accepts that and the legacy "http" alias.
            entry = {"url": s.url, "transport": s.transport}
            if s.headers:
                entry["headers"] = s.headers
        else:
            logger.warning(f"unknown transport {s.transport!r} for server {s.name!r}")
            continue
        config[s.name] = entry
    return config


async def _build_client(config: dict[str, dict[str, Any]]) -> Any:
    """Build a MultiServerMCPClient; return None if the dep isn't installed."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except ImportError as e:
        logger.warning(f"langchain-mcp-adapters not installed; skipping MCP: {e}")
        return None
    return MultiServerMCPClient(config)


# --- legacy alias --------------------------------------------------------

async def load_template_mcp_tools(template_id: UUID | str | None) -> list[BaseTool]:
    """Backwards-compat wrapper. Prefer ``load_agent_mcp_tools(view)``.

    Resolves the template to an ``AgentView`` and delegates. Kept so
    older callers (tests, fixtures) keep working; new code should
    always project to a view first.
    """
    if template_id is None:
        return []
    from sqlalchemy import select as _select

    from app.agents.views import AgentView
    from app.core.db import AsyncSessionLocal
    from app.models.agent_template import AgentTemplate

    async with AsyncSessionLocal() as session:
        tpl = await session.scalar(
            _select(AgentTemplate).where(AgentTemplate.id == UUID(str(template_id)))
        )
        if tpl is None:
            return []
        view = AgentView(
            id=tpl.id,
            kind="template",
            enabled=tpl.enabled,
            system_prompt=tpl.system_prompt,
            model=tpl.model,
            knowledge_base=tpl.knowledge_base,
            llm_sources=list(tpl.llm_sources),
            mcp_server_ids=[m.id for m in tpl.mcp_servers],
        )
    return await load_agent_mcp_tools(view)