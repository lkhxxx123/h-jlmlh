# app/services/widget_session_service.py
"""CRUD on ``WidgetSession`` rows + ownership checks.

One visitor (UUID v4 in browser localStorage) gets one default
session per widget token. The partial unique index
``uq_widget_sessions_default_per_visitor`` enforces this at the DB
level (PostgreSQL); sqlite (tests) silently accepts the clause
without enforcing it, so we also do an explicit ``SELECT ... WHERE
is_default = true`` here as a portable backstop.

``is_default`` semantics:
- ``POST /sessions`` returns-or-creates the (token, visitor) default row.
- ``POST /sessions/new`` creates a non-default row.
- An admin can promote any session to default via the partial unique
  constraint silently kicking in (PostgreSQL only).

Sessions are CASCADE-deleted when their token is removed; messages
CASCADE from sessions. The whole tree goes away on revoke-and-delete.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.widget_session import WidgetSession


class WidgetSessionNotFound(Exception):
    pass


class WidgetSessionService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get_or_create_default(
        self, *, widget_token_id: UUID, visitor_id: str,
    ) -> WidgetSession:
        """Find the existing default row for (token, visitor) or create it.

        The unique-index fast path is the WHERE filter; if nothing comes
        back we insert a fresh row and refresh. The race where two
        concurrent requests both insert a default is rare (same visitor,
        same browser) and the partial unique index will reject the
        loser in PostgreSQL — we let the IntegrityError bubble up to the
        route layer, which retries the SELECT.
        """
        existing = await self._s.scalar(
            select(WidgetSession).where(
                WidgetSession.widget_token_id == widget_token_id,
                WidgetSession.visitor_id == visitor_id,
                WidgetSession.is_default.is_(True),
            )
        )
        if existing is not None:
            return existing
        sess = WidgetSession(
            widget_token_id=widget_token_id,
            visitor_id=visitor_id,
            is_default=True,
        )
        self._s.add(sess)
        await self._s.commit()
        await self._s.refresh(sess)
        return sess

    async def create_new(
        self, *, widget_token_id: UUID, visitor_id: str, title: str | None = None,
    ) -> WidgetSession:
        """Create a non-default session (the "new chat" button)."""
        sess = WidgetSession(
            widget_token_id=widget_token_id,
            visitor_id=visitor_id,
            is_default=False,
            title=title or "新会话",
        )
        self._s.add(sess)
        await self._s.commit()
        await self._s.refresh(sess)
        return sess

    async def list_for_visitor(
        self, *, widget_token_id: UUID, visitor_id: str,
    ) -> list[WidgetSession]:
        result = await self._s.scalars(
            select(WidgetSession)
            .where(
                WidgetSession.widget_token_id == widget_token_id,
                WidgetSession.visitor_id == visitor_id,
            )
            .order_by(WidgetSession.created_at.desc())
        )
        return list(result)

    async def verify_ownership(
        self,
        *,
        widget_token_id: UUID,
        visitor_id: str,
        session_id: UUID | str,
    ) -> WidgetSession:
        """Load a session iff it belongs to (token, visitor).

        Raises ``WidgetSessionNotFound`` for any mismatch — the route
        layer maps that to 404 (we don't distinguish "wrong visitor"
        from "wrong session id" on the wire so visitors can't probe
        other sessions' ids).
        """
        sid = session_id if isinstance(session_id, UUID) else UUID(str(session_id))
        sess = await self._s.get(WidgetSession, sid)
        if sess is None:
            raise WidgetSessionNotFound(str(sid))
        if sess.widget_token_id != widget_token_id or sess.visitor_id != visitor_id:
            raise WidgetSessionNotFound(str(sid))
        return sess

    # ---- share-link mode -------------------------------------------------
    # Visitors hitting /chat/{slug} are anonymous but get per-browser
    # sessions keyed by a localStorage UUID v4, same shape as the embed
    # flow. The token column stays NULL; widget_agent_id carries the
    # link. Default uniqueness still applies per (agent, visitor).

    async def get_or_create_default_for_agent(
        self, *, widget_agent_id: UUID, visitor_id: str,
    ) -> WidgetSession:
        existing = await self._s.scalar(
            select(WidgetSession).where(
                WidgetSession.widget_agent_id == widget_agent_id,
                WidgetSession.visitor_id == visitor_id,
                WidgetSession.is_default.is_(True),
            )
        )
        if existing is not None:
            return existing
        sess = WidgetSession(
            widget_agent_id=widget_agent_id,
            visitor_id=visitor_id,
            is_default=True,
        )
        self._s.add(sess)
        await self._s.commit()
        await self._s.refresh(sess)
        return sess

    async def list_for_agent_visitor(
        self, *, widget_agent_id: UUID, visitor_id: str,
    ) -> list[WidgetSession]:
        result = await self._s.scalars(
            select(WidgetSession)
            .where(
                WidgetSession.widget_agent_id == widget_agent_id,
                WidgetSession.visitor_id == visitor_id,
            )
            .order_by(WidgetSession.created_at.desc())
        )
        return list(result)

    async def verify_ownership_for_agent(
        self,
        *,
        widget_agent_id: UUID,
        visitor_id: str,
        session_id: UUID | str,
    ) -> WidgetSession:
        """Same semantics as the token-mode verify: 404 on any mismatch,
        no distinction between "wrong visitor" and "wrong id" so visitors
        can't probe other sessions' ids.
        """
        from uuid import UUID as _UUID
        sid = session_id if isinstance(session_id, _UUID) else _UUID(str(session_id))
        sess = await self._s.get(WidgetSession, sid)
        if sess is None:
            raise WidgetSessionNotFound(str(sid))
        if sess.widget_agent_id != widget_agent_id or sess.visitor_id != visitor_id:
            raise WidgetSessionNotFound(str(sid))
        return sess