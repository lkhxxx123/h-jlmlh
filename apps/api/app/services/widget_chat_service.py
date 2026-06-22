# app/services/widget_chat_service.py
"""Orchestrate one turn of an anonymous widget chat session.

Mirror of ``ChatService.stream_reply`` minus the user/conversation
plumbing: this is the visitor-facing equivalent that reads its agent
config from a ``WidgetAgent`` and persists messages to
``widget_messages`` instead of ``messages``.

MVP: only the chat jlmlh is dispatched. RAG (KB-backed) is *not* yet
implemented for widget flow — the view exposes ``knowledge_base`` but
we don't switch to the RAG dispatcher here. Adding it later is a
matter of importing ``run_rag`` and branching on ``_view_uses_rag``;
left out today to keep the widget scope tight.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, AsyncIterator

from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.chat_agent import run_chat_turn
from app.agents.views import build_widget_agent_view
from app.llm.router import (
    LLMRouter, NoAvailableSourceError, ProviderExhaustedError,
    SourceSelector, UnknownProviderError,
)
from app.models.widget_agent import WidgetAgent
from app.models.widget_message import WidgetMessage
from app.services.widget_session_service import WidgetSessionNotFound, WidgetSessionService

logger = logging.getLogger(__name__)


_ROUTER_PROVIDER_ERRORS = (
    UnknownProviderError, NoAvailableSourceError, ProviderExhaustedError,
)


def _to_uuid(value: str | uuid.UUID) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


async def _pick_widget_llm(
    router: LLMRouter,
    view,
) -> tuple[Any | None, str | None]:
    """Same picker contract as ``chat_service._pick_llm`` but driven by
    a widget_agent view. No ``chosen_model`` from the caller — the
    view's ``model`` (or the conversation/visitor would normally
    provide one) is the only hint.

    If the widget_agent has zero LLM sources attached we fall back to
    the global pool (matches chat_service semantics: empty attach =
    "no restriction").
    """
    selector = SourceSelector(router._session, alpha=router._alpha)
    try:
        src = await selector.pick_any(
            allowed_source_ids=(
                [str(s.id) for s in view.llm_sources] if view.llm_sources else None
            ),
        )
    except Exception as e:
        logger.error(f"widget source pick failed: {e}")
        return None, None
    if src is None:
        logger.error("no enabled LLM source available for widget")
        return None, None

    model_for_provider = src.default_model or view.model
    try:
        llm = await router.build(
            provider=src.provider, model=model_for_provider,
        )
        return llm, model_for_provider
    except _ROUTER_PROVIDER_ERRORS as e:
        logger.error(f"router.build failed for widget source {src.name}: {e}")
        return None, None


class WidgetChatService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        router: LLMRouter | None = None,
    ) -> None:
        self._s = session
        self._router = router or LLMRouter(session)
        self._sessions = WidgetSessionService(session)

    async def list_messages(
        self,
        *,
        widget_token_id: uuid.UUID,
        visitor_id: str,
        session_id: str,
    ) -> list[WidgetMessage]:
        sess = await self._sessions.verify_ownership(
            widget_token_id=widget_token_id,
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
        widget_token_id: uuid.UUID,
        visitor_id: str,
        session_id: str,
        user_content: str,
    ) -> AsyncIterator[dict[str, Any]]:
        sess = await self._sessions.verify_ownership(
            widget_token_id=widget_token_id,
            visitor_id=visitor_id,
            session_id=session_id,
        )
        wa = await self._get_agent_for_session(sess)
        async for ev in _stream_reply_core(
            self._s, self._router, sess, wa, user_content,
        ):
            yield ev

    # ----- helpers ----------------------------------------------------------

    async def _get_agent_for_session(self, sess) -> WidgetAgent | None:
        """Reach the WidgetAgent via the session's token relationship.

        The session row's ``widget_token`` is joined-loaded (lazy="joined")
        so this is one round trip; from there we read ``widget_agent_id``
        and re-fetch the agent row with eager-loaded relationships.
        """
        token = sess.widget_token
        return await self._s.scalar(
            select(WidgetAgent).where(WidgetAgent.id == token.widget_agent_id)
        )


async def _stream_reply_core(
    s: AsyncSession,
    router: LLMRouter,
    sess,
    wa: WidgetAgent | None,
    user_content: str,
    *,
    persist: bool = True,
) -> AsyncIterator[dict[str, Any]]:
    """Shared chat-loop for both embed (token) and share-link (agent) modes.

    The session can carry either ``widget_token_id`` (embed) or
    ``widget_agent_id`` (share link); the ``wa`` argument is already
    resolved by the caller so we don't care which path the caller took.

    ``persist`` gates whether messages are written to the DB and
    whether prior history is loaded into the LLM context. The embed
    flow always passes the default (``True``). The public share flow
    passes ``wa.history_enabled`` so admins can opt specific agents
    into ephemeral mode — no message rows, each turn is a clean
    system_prompt + current user_msg. The session row is still created
    upstream either way (visitor counts must keep working).
    """
    if wa is None or not wa.enabled:
        yield {"type": "error", "code": "agent_disabled",
               "message": "widget agent is missing or disabled"}
        return

    view = await build_widget_agent_view(wa, s)

    # 1) persist the user message (skipped when persist=False)
    if persist:
        user_msg = WidgetMessage(
            widget_session_id=sess.id,
            role="user",
            content=user_content,
        )
        s.add(user_msg)
        await s.commit()
        await s.refresh(user_msg)
    else:
        # No DB write; the LLM gets only the current user message below.
        user_msg = None

    # 2) load history (oldest → newest) — exclude the message we just
    # persisted, since run_chat_turn appends the new user message itself.
    # When persist=False there is no prior history to load, so feed the
    # LLM an empty list — each turn becomes system_prompt + user_msg.
    history = (
        await _load_history(s, sess.id, exclude_msg_id=user_msg.id)
        if persist else []
    )

    # 3) build LLM
    llm, resolved_model = await _pick_widget_llm(router, view)
    if llm is None:
        yield {"type": "error", "code": "no_provider",
               "message": "no LLM provider available"}
        return

    # 4) load tools
    from app.tools import LOCAL_TOOLS
    mcp_tools = await _load_widget_mcp_tools(view)
    tools = list(LOCAL_TOOLS) + list(mcp_tools)

    # 5) system prompt
    system_prompt = (
        view.system_prompt if view.system_prompt
        else _load_default_widget_prompt()
    )

    # 6) meta event (caller stamps the canonical message_id). Always
    # emitted — the frontend uses it to promote the placeholder bubble
    # id even when the response is ephemeral.
    assistant_msg_id = str(uuid.uuid4())
    yield {
        "type": "meta",
        "message_id": assistant_msg_id,
        "model": resolved_model or view.model,
    }

    # 7) drive the jlmlh, accumulate text + usage
    full_text_parts: list[str] = []
    usage_in = 0
    usage_out = 0
    try:
        async for ev in run_chat_turn(
            llm=llm, tools=tools, system_prompt=system_prompt,
            history=history, user_content=user_content,
        ):
            et = ev.get("type")
            if et == "delta":
                full_text_parts.append(ev.get("text", ""))
            elif et == "done":
                u = ev.get("usage") or {}
                usage_in = int(u.get("input", 0) or 0)
                usage_out = int(u.get("output", 0) or 0)
                ev["message_id"] = assistant_msg_id
            yield ev
    except Exception as e:
        logger.exception("widget chat jlmlh error")
        yield {"type": "error", "code": "agent_error", "message": str(e)}
        return

    # 8) persist assistant message with usage (skipped when persist=False)
    if persist:
        assistant_msg = WidgetMessage(
            id=_to_uuid(assistant_msg_id),
            widget_session_id=sess.id,
            role="assistant",
            content="".join(full_text_parts),
            tokens_in=usage_in or None,
            tokens_out=usage_out or None,
        )
        s.add(assistant_msg)
        await s.commit()


async def _load_history(
    s: AsyncSession,
    session_id: uuid.UUID,
    *,
    exclude_msg_id: uuid.UUID,
    limit: int = 20,
) -> list:
    result = await s.scalars(
        select(WidgetMessage)
        .where(
            WidgetMessage.widget_session_id == session_id,
            WidgetMessage.id != exclude_msg_id,
        )
        .order_by(WidgetMessage.created_at.desc())
        .limit(limit)
    )
    rows = list(reversed(list(result)))
    out = []
    for m in rows:
        if m.role == "user":
            out.append(HumanMessage(content=m.content))
        elif m.role == "assistant":
            out.append(AIMessage(content=m.content))
        # tool/system messages are skipped for now — widget flow is
        # conversation-level, not tool-level.
    return out


async def _load_widget_mcp_tools(view) -> list:
    """Load MCP tools for a widget view.

    Thin wrapper that lets ``stream_reply`` keep its imports local —
    we import here to avoid pulling ``app.mcp.loader`` at module load
    (it transitively imports langchain-mcp-adapters which is heavy).
    """
    from app.mcp.loader import load_agent_mcp_tools
    return await load_agent_mcp_tools(view)


def _load_default_widget_prompt() -> str:
    """Same fallback as ``chat_default`` for the chat jlmlh. Loaded
    lazily so widget doesn't pay for the agent prompt registry at import."""
    from app.agents.factory import load_prompt
    return load_prompt("chat_default")