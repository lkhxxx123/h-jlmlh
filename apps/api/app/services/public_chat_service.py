# app/services/public_chat_service.py
"""Public share-link chat — anonymous visitors hitting /chat/{share_slug}.

Mirror of ``WidgetChatService`` for visitors who arrive via a share URL
rather than an embedded ``<script>`` tag. The session stores
``widget_agent_id`` instead of ``widget_token_id``, but otherwise the
chat jlmlh, message persistence, and history loading are identical
— both flavors share ``_stream_reply_core`` in
``widget_chat_service``.

Privacy gate is the ``is_public`` flag on ``WidgetAgent``: an admin
must explicitly opt in before the slug is resolvable. The slug itself
is not secret (it appears in the URL), so ``is_public`` is what
matters.
"""
from __future__ import annotations

import uuid
from typing import Any, AsyncIterator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.router import LLMRouter
from app.models.widget_agent import WidgetAgent
from app.models.widget_message import WidgetMessage
from app.services.widget_agent_service import WidgetAgentService
from app.services.widget_chat_service import _stream_reply_core
from app.services.widget_session_service import (
    WidgetSessionNotFound, WidgetSessionService,
)


class WidgetAgentNotPublic(Exception):
    pass


class PublicChatService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        router: LLMRouter | None = None,
    ) -> None:
        self._s = session
        self._router = router or LLMRouter(session)
        self._agents = WidgetAgentService(session)
        self._sessions = WidgetSessionService(session)

    async def get_public_agent(self, slug: str) -> WidgetAgent:
        wa = await self._agents.get_by_slug(slug)
        if wa is None:
            raise WidgetAgentNotPublic(slug)
        return wa

    async def list_messages(
        self,
        *,
        widget_agent_id: uuid.UUID,
        visitor_id: str,
        session_id: str,
    ) -> list[WidgetMessage]:
        sess = await self._sessions.verify_ownership_for_agent(
            widget_agent_id=widget_agent_id,
            visitor_id=visitor_id,
            session_id=session_id,
        )
        result = await self._s.scalars(
            select(WidgetMessage)
            .where(WidgetMessage.widget_session_id == sess.id)
            .order_by(WidgetMessage.created_at.asc())
        )
        return list(result)

    async def stream_reply(
        self,
        *,
        widget_agent_id: uuid.UUID,
        visitor_id: str,
        session_id: str,
        user_content: str,
    ) -> AsyncIterator[dict[str, Any]]:
        sess = await self._sessions.verify_ownership_for_agent(
            widget_agent_id=widget_agent_id,
            visitor_id=visitor_id,
            session_id=session_id,
        )
        wa = sess.widget_agent
        # Re-check at request time — admin may have flipped is_public off
        # between when the visitor landed on the page and sent the message.
        if wa is None or not wa.is_public or not wa.enabled:
            yield {"type": "error", "code": "agent_disabled",
                   "message": "share link is no longer available"}
            return

        # ``history_enabled`` controls whether messages are persisted and
        # whether prior history is loaded for the LLM context. When
        # false, each turn is independent (system_prompt + current
        # user message only). Sessions are still created upstream so
        # visitor counts keep working.
        async for ev in _stream_reply_core(
            self._s, self._router, sess, wa, user_content,
            persist=wa.history_enabled,
        ):
            yield ev