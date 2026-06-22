# app/services/chat_service.py
"""Orchestrates one turn of a conversation: persist the user message,
load history, run the right agent (chat jlmlh or RAG plan-and-execute),
stream SSE events, persist the assistant message with token usage.

Agent selection
---------------
We pick the agent based on whether the conversation's template has a
knowledge base attached. RAG only adds value when there's a KB to query,
so plain chat templates skip the plan/execute overhead.

Persistence model
-----------------
- User message → written to ``messages`` table before invoking the
  agent, so the conversation list updates immediately.
- Agent runs, streaming events. The streamed events are the source of
  truth for the UI; we don't wait for the agent to finish before showing
  deltas.
- Assistant message → written to ``messages`` table after the agent
  finishes, with accumulated ``tokens_in`` / ``tokens_out`` from the
  full turn.
- Token usage → emitted in the SSE ``done.usage`` payload so the UI
  can show it in the assistant bubble footer.

The Postgres checkpointer (see app.agents.checkpointer) is initialized
at startup and the schema is provisioned, but we currently don't
checkpoint mid-turn: each HTTP request is one full turn, and the DB
is the canonical store of conversation history.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, AsyncIterator, Callable

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.chat_agent import run_chat_turn
from app.agents.factory import load_prompt
from app.agents.rag_agent import run_rag
from app.agents.views import build_template_view
from app.llm.router import (
    LLMRouter, NoAvailableSourceError, ProviderExhaustedError,
    SourceSelector, UnknownProviderError,
)
from app.models.conversation import Conversation
from app.models.message import Message, Role
from app.mcp.loader import load_agent_mcp_tools, load_mcp_tools
from app.services.conversation_service import ConversationService

logger = logging.getLogger(__name__)


LlmFactory = Callable[..., BaseChatModel]


# Errors the LLMRouter can raise that we treat as "no provider available"
# for the purpose of falling through to the next provider candidate.
_ROUTER_PROVIDER_ERRORS = (UnknownProviderError, NoAvailableSourceError, ProviderExhaustedError)


def _to_uuid(value: str | uuid.UUID) -> uuid.UUID:
    """Coerce a string/UUID into a uuid.UUID for use in UUID(as_uuid=True) columns."""
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


async def _pick_llm(
    router: LLMRouter, chosen_model: str | None,
    *,
    allowed_source_ids: list[str] | None = None,
) -> tuple[BaseChatModel | None, str | None]:
    """Build an LLM with cross-provider source picking. Returns ``(llm, resolved_model)``.

    Picks a single source from the entire allowed pool (regardless of
    provider), weighted by each source's effective weight. The picked
    source's `provider` is then used to construct the correct SDK via
    `router.build()`. This way an agent template can attach sources
    from multiple providers (e.g. an OpenAI-protocol DeepSeek source
    plus an Anthropic-protocol Zhipu GLM source) and traffic actually
    distributes across them per turn.

    Model resolution: the picked source's `default_model` (admin-
    configured) wins over the request's `chosen_model`. Rationale: a
    conversation can store an obsolete model name (e.g.
    ``"gpt-4o-mini"`` from a previous OpenAI-only setup) while the
    active template attaches only DeepSeek/Zhipu sources — passing the
    obsolete name to those APIs yields a 400 and a silent empty
    response. The source's own `default_model` is what the admin
    actually configured, so it wins. If a source has no `default_model`
    configured, fall back to the requested `chosen_model` as a hint.

    `allowed_source_ids` (optional) carves the per-agent subset out of
    the global pool — see `agent_templates.llm_sources`. None / empty
    = global pool.
    """
    if router._llm_factory is not None:
        # Test seam / passthrough mode: no DB, just call factory with
        # chosen_model and an "openai" provider (the integration test
        # patches both).
        try:
            llm = await router.build(
                provider="openai", model=chosen_model,
                allowed_source_ids=allowed_source_ids,
            )
            return llm, chosen_model
        except _ROUTER_PROVIDER_ERRORS as e:
            logger.error(f"no LLM provider available (test seam): {e}")
            return None, None

    # Production path: peek at the entire allowed pool (cross-provider).
    selector = SourceSelector(router._session, alpha=router._alpha)
    try:
        src = await selector.pick_any(allowed_source_ids=allowed_source_ids)
    except Exception as e:
        logger.error(f"source pick failed: {e}")
        return None, None
    if src is None:
        logger.error("no enabled LLM source available in the allowed set")
        return None, None

    # Source's default_model (admin's choice) wins; fall back to
    # chosen_model only if source has no default configured.
    model_for_provider = src.default_model or chosen_model
    try:
        llm = await router.build(
            provider=src.provider, model=model_for_provider,
            allowed_source_ids=allowed_source_ids,
        )
        return llm, model_for_provider
    except _ROUTER_PROVIDER_ERRORS as e:
        logger.error(f"router.build failed for source {src.name}: {e}")
        return None, None


def _view_uses_rag(view) -> bool:
    """True if the agent view has an enabled KB.

    Drives the chat/RAG agent switch. The view may link a KB that's
    disabled; we only count enabled ones. The template→KB relationship is
    singular (one KB per agent), so this is a straight check.
    """
    if view is None or not getattr(view, "enabled", False):
        return False
    kb = getattr(view, "knowledge_base", None)
    return kb is not None and getattr(kb, "enabled", False)


class ChatService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        llm_factory: LlmFactory | None = None,
        router: LLMRouter | None = None,
    ) -> None:
        self._s = session
        # Backwards-compat: callers (and the integration test) can
        # pass a plain `llm_factory` to skip the DB-backed router
        # entirely. When set, the router is constructed in passthrough
        # mode — `build()` just calls the factory.
        self._llm_factory = llm_factory
        self._router = router or LLMRouter(
            session, llm_factory=llm_factory,
        )
        self._conversations = ConversationService(session)

    async def stream_reply(
        self, *, user_id: str, conversation_id: str, user_content: str,
        model: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        conv = await self._conversations.get_for_user(
            conversation_id=conversation_id, user_id=user_id
        )
        conv_uuid = _to_uuid(conversation_id)

        # 1) persist the user message
        user_msg = Message(
            conversation_id=conv_uuid, role=Role.user, content=user_content,
        )
        self._s.add(user_msg)
        await self._s.commit()
        await self._s.refresh(user_msg)

        # 2) load history (oldest → newest). The jlmlh graph uses this
        # list as its context. The new user message is appended to
        # build_initial_state — the graph never sees the one we just
        # persisted, to avoid double-counting.
        history = await self._load_history(conversation_id)

        # 3) build LLM with provider fallback
        template = conv.agent_template
        view = build_template_view(template)
        chosen_model = (
            model
            or conv.model
            or (view.model if view.enabled else None)
        )
        # Restrict the source pool to whatever this template attached.
        # Empty attach list = global pool (None is what _pick_llm checks).
        # `view.llm_sources` was populated eagerly by the factory from the
        # selectin-loaded relationship, so this is in-memory.
        if view.enabled and view.llm_sources:
            allowed_source_ids = [str(s.id) for s in view.llm_sources]
        else:
            allowed_source_ids = None
        llm, resolved_model = await _pick_llm(
            self._router, chosen_model, allowed_source_ids=allowed_source_ids,
        )
        if llm is None:
            yield {"type": "error", "code": "no_provider",
                   "message": "no LLM provider available"}
            return

        # 4) load tools
        from app.tools import LOCAL_TOOLS

        if view.enabled:
            mcp_tools = await load_agent_mcp_tools(view)
        else:
            mcp_tools = await load_mcp_tools()
        tools = list(LOCAL_TOOLS) + list(mcp_tools)

        # 5) system prompt
        system_prompt = (
            (view.system_prompt if view.enabled and view.system_prompt else None)
            or conv.system_prompt
        ) or load_prompt("chat_default")

        # 6) emit meta with the (eventual) assistant message id. The
        # `model` field reflects what the underlying LLM call will
        # actually use (source's default_model when available) — not
        # the conversation-stored name, which can be stale across
        # config changes.
        assistant_msg_id = str(uuid.uuid4())
        yield {
            "type": "meta",
            "message_id": assistant_msg_id,
            "model": resolved_model or conv.model,
        }

        # 7) dispatch to the right agent. Both dispatchers are async
        # generators — they yield SSE events inline (deltas, tool calls,
        # done). The done event carries the accumulated usage, so the
        # caller doesn't need a separate return channel.
        full_text_parts: list[str] = []
        usage_in = 0
        usage_out = 0

        use_rag = _view_uses_rag(view)
        dispatcher = self._run_rag if use_rag else self._run_chat_jlmlh
        try:
            async for ev in dispatcher(
                llm=llm, tools=tools, system_prompt=system_prompt,
                history=history, user_content=user_content,
            ):
                ev_type = ev.get("type")
                if ev_type == "delta":
                    full_text_parts.append(ev.get("text", ""))
                elif ev_type == "done":
                    u = ev.get("usage") or {}
                    usage_in = int(u.get("input", 0) or 0)
                    usage_out = int(u.get("output", 0) or 0)
                    # Stamp the canonical assistant message id onto the
                    # agent's done event so the UI can persist the right
                    # row. (The agent picks its own id internally; the
                    # caller is the source of truth for the message row.)
                    ev["message_id"] = assistant_msg_id
                yield ev
        except Exception as e:
            logger.exception("agent dispatch error")
            yield {"type": "error", "code": "agent_error", "message": str(e)}
            return

        # 8) persist assistant message with token usage
        assistant_msg = Message(
            id=_to_uuid(assistant_msg_id),
            conversation_id=conv_uuid,
            role=Role.assistant,
            content="".join(full_text_parts),
            tokens_in=usage_in or None,
            tokens_out=usage_out or None,
        )
        self._s.add(assistant_msg)
        await self._s.commit()

        # 9) auto-title
        if conv.title == "New conversation" and user_content:
            conv.title = user_content[:60]
            await self._s.commit()

    # ----- agent dispatchers ------------------------------------------------

    async def _run_chat_jlmlh(
        self, *, llm, tools, system_prompt, history, user_content,
    ) -> AsyncIterator[dict[str, Any]]:
        """Thin wrapper around ``chat_agent.run_chat_turn``.

        The jlmlh logic (graph build, stream parsing, step / tool_call
        / done emission) lives in ``app.agents.chat_agent`` so that
        ``WidgetChatService`` can reuse the exact same control loop with
        its own LLM/tools/source-of-truth. This wrapper exists mainly to
        preserve the existing dispatcher dispatch shape (``_run_chat_jlmlh``
        vs ``_run_rag``); the body just delegates.
        """
        async for ev in run_chat_turn(
            llm=llm, tools=tools, system_prompt=system_prompt,
            history=history, user_content=user_content,
        ):
            yield ev

    async def _run_rag(
        self, *, llm, tools, system_prompt, history, user_content,
    ) -> AsyncIterator[dict[str, Any]]:
        """Run the RAG plan-and-execute agent; yield SSE events.

        The RAG agent emits its own ``done`` with usage. We re-emit all
        its events verbatim (with a sanitized message_id on done).
        """
        config = {"configurable": {"max_steps": 6, "max_errors": 2}}
        try:
            async for ev in run_rag(
                llm=llm, tools=tools, system_prompt=system_prompt,
                history=history, user_content=user_content, config=config,
            ):
                if ev.get("type") == "done":
                    # Strip the rag_agent's own message_id; the caller
                    # stamps the canonical one.
                    ev["message_id"] = ""
                yield ev
        except Exception as e:
            logger.exception("RAG agent error")
            yield {"type": "error", "code": "rag_error", "message": str(e)}

    # ----- helpers ----------------------------------------------------------

    async def _load_history(self, conversation_id: str, limit: int = 20) -> list:
        result = await self._s.scalars(
            select(Message)
            .where(Message.conversation_id == _to_uuid(conversation_id))
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        rows = list(reversed(list(result)))
        out = []
        for m in rows:
            if m.role == Role.user:
                out.append(HumanMessage(content=m.content))
            elif m.role == Role.assistant:
                out.append(AIMessage(content=m.content))
        return out
