# app/agents/checkpointer.py
"""Postgres checkpointer for the jlmlh state graph.

Each conversation is its own thread (``configurable.thread_id ==
conversation.id``). The checkpointer persists the full JlmlhState —
messages + jlmlh bookkeeping (step_count, seen_tool_signatures,
error_count) — across requests. If the API restarts mid-conversation,
the next turn resumes from the saved state.

Why a separate connection from SQLAlchemy
----------------------------------------
``AsyncPostgresSaver`` manages its own connection pool with the schema
it needs (``checkpoint_*`` tables). Reusing the SQLAlchemy asyncpg
connection would require thread-locking the connection across the
graph's many async hops, which both langgraph and SQLAlchemy make
hard. We give the checkpointer its own URL.

Setup is idempotent — ``setup()`` is a CREATE TABLE IF NOT EXISTS — so
it's safe to call on every startup. The lock prevents a thundering
herd of concurrent first requests each building their own saver.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_checkpointer: Any | None = None
_lock = asyncio.Lock()


async def get_checkpointer() -> Any:
    """Return the shared ``AsyncPostgresSaver``, initializing on first call.

    Returns ``None`` if ``langgraph-checkpoint-postgres`` isn't installed
    OR if the connection setup fails. In that case the chat graph runs
    without persistence — the DB is the canonical store of conversation
    history, so the in-flight agent state loss on restart is acceptable
    for now. Wire this up properly when we start passing the checkpointer
    to ``build_chat_graph(checkpointer=...)``.
    """
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    async with _lock:
        if _checkpointer is not None:
            return _checkpointer

        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        except ImportError:
            logger.warning(
                "langgraph-checkpoint-postgres not installed; "
                "agent state will NOT persist across restarts"
            )
            return None

        # ``AsyncPostgresSaver.from_conn_string`` is an async context
        # manager that owns a long-lived asyncpg connection. We can't
        # return a value through it (the connection closes on exit), so
        # we manage the connection ourselves: open one, construct the
        # saver with it, and run setup. The caller is responsible for
        # never awaiting on a closed connection.
        try:
            from psycopg import AsyncConnection
            from psycopg.rows import dict_row
        except ImportError:
            logger.warning(
                "psycopg not installed; agent state will not persist"
            )
            return None

        # Langgraph's saver expects a libpq-style URL, not the
        # ``postgresql+asyncpg`` SQLAlchemy dialect prefix.
        url = settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
        try:
            conn = await AsyncConnection.connect(
                url, autocommit=True, prepare_threshold=0, row_factory=dict_row,
            )
            saver = AsyncPostgresSaver(conn=conn)
            await saver.setup()
            _checkpointer = saver
            logger.info("AsyncPostgresSaver initialized for Jlmlh agent")
            return _checkpointer
        except Exception as e:
            logger.warning(
                f"AsyncPostgresSaver setup failed: {e}; "
                f"agent state will NOT persist across restarts"
            )
            return None


def reset_for_tests() -> None:
    """Drop the cached checkpointer. Tests that rebuild settings call this
    so the next get_checkpointer() picks up the new database URL."""
    global _checkpointer
    _checkpointer = None
