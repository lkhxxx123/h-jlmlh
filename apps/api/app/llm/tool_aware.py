"""Tool-aware wrapper for BaseChatModel.

Problem
-------
``langchain-anthropic`` (and to a lesser extent ``langchain-openai``)
exposes two parallel call paths:

- ``_agenerate(messages, ...)`` — non-streaming, returns a single
  ``ChatResult``.
- ``_astream(messages, ...)`` — streaming, yields ``ChatGenerationChunk``.

Some provider implementations (observed against ``MiniMax-M3`` on
``https://api.minimaxi.com/anthropic``) **emit tool_use blocks only
on the streaming path**. The non-streaming path returns plain
``end_turn`` text. Concretely:

- ``await llm.bind_tools([t]).ainvoke([...])`` → ``tool_calls=[]``,
  LLM responds with "I can't fetch weather" type refusal.
- ``async for c in llm.bind_tools([t]).astream([...])`` →
  ``AIMessageChunk.tool_call_chunks`` carries the correct
  ``tool_use`` block, ``tool_calls`` resolved at chunk end.

The bug surfaces in langgraph's ``call_agent`` node (see
``app/agents/chat_agent.py:329``) which calls ``model.ainvoke(messages)``.
``ainvoke`` routes to ``_agenerate`` — so the LLM never actually
decides to call a tool, and ``should_continue`` (line 354) sees
``tool_calls == []`` and returns ``END``. From the user's perspective
the agent "answered" the question with a refusal, with no tool call
ever dispatched.

What this module does
---------------------
``ToolAwareChatModel`` wraps any ``BaseChatModel`` and reroutes
``_agenerate`` to the underlying ``_astream`` **whenever tools are
bound**. Streaming chunks are accumulated back into a single
``ChatResult`` whose ``AIMessage.tool_calls`` field is populated
correctly (langchain's chunk aggregator already does this — we just
let it run by going through the stream path). When no tools are
bound, the call is delegated to the underlying ``_agenerate``
unchanged.

This is a **provider-agnostic** layer:

- For providers where non-streaming already works (e.g. real Anthropic
  Claude) the streaming detour adds a few ms and an extra chunk
  merge; ``tool_calls`` still resolves correctly. The merge is a
  no-op semantically.
- For providers where only streaming triggers tool_use (MiniMax-M3,
  some gateways that wrap Claude), this is the difference between
  "the tool was called" and "the LLM said sorry".

What it does NOT do
-------------------
- It does not parse tool calls itself. The provider's ``_astream``
  still owns the protocol decoding; we just guarantee we go through
  it.
- It does not retry on streaming errors. The router's
  ``ResilientChatModel`` (which wraps this wrapper) still owns retry
  semantics — when the underlying stream raises, the exception
  propagates through ``_agenerate`` and the router's outer loop
  decides whether to switch sources.

Interaction with ``ResilientChatModel``
---------------------------------------
``ResilientChatModel._convert_tools_for_call`` already documents the
"don't call ``_agenerate`` on a RunnableBinding — kwargs are
silently dropped" trap. The same trap applies here. We therefore
also go through the RunnableBinding's ``bound.kwargs['tools']``
extraction to thread tools into the upstream request body, rather
than passing a binding object to ``_astream``.

This wrapper is constructed and applied at the ``LLMRouter.build``
boundary (see ``app/llm/router.py``), so call sites in
``chat_service`` / ``widget_chat_service`` and the langgraph
jlmlh stay unchanged.
"""
from __future__ import annotations

import logging
from typing import Any, AsyncIterator, Optional, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable

logger = logging.getLogger(__name__)


class ToolAwareChatModel(BaseChatModel):
    """A ``BaseChatModel`` that always uses the streaming path when
    tools are bound, so the underlying provider's tool_use emission
    is honored.

    Construction:
        ``ToolAwareChatModel(underlying=some_chat_model)``
        ``.bind_tools([t1, t2])`` → returns a new ToolAwareChatModel
        with the tools captured.

    LangChain interface:
        - ``bind_tools(tools)`` — returns a new wrapper with tools
          captured. ``kwargs`` from the upstream provider's binding
          shape are also accepted.
        - ``_agenerate(messages, ...)`` — the only method we override.
          When tools are bound, this calls ``_astream`` and
          accumulates chunks into a single ``AIMessage`` + ``ChatResult``.
          When no tools are bound, delegates to ``underlying._agenerate``
          (no behavior change for non-tool calls).
        - ``_astream(messages, ...)`` — delegates to ``underlying._astream``.
          Kept so direct streaming callers (the chat SSE path) still
          get chunks.

    Why a per-instance tools list instead of relying on
    ``RunnableBinding``:
        Same trap as ``ResilientChatModel`` — calling
        ``underlying._agenerate(_astream)`` on a binding object
        bypasses the binding's kwargs. We capture tools on the
        wrapper itself and thread them through the underlying
        provider's expected kwarg shape at call time.
    """

    # Distinct from real providers so introspection / serialization
    # doesn't mistake us for one.
    @property
    def _llm_type(self) -> str:
        return "jlmlh-tool-aware"

    def __init__(
        self,
        *,
        underlying: BaseChatModel,
        tools: Optional[Sequence[Any]] = None,
        tool_kwargs: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__()
        self._underlying = underlying
        self._tools: list[Any] = list(tools) if tools else []
        self._tool_kwargs: dict[str, Any] = dict(tool_kwargs or {})

    # ----- LangChain-required overrides -----

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {
            "underlying_type": self._underlying._llm_type,
            "tool_count": len(self._tools),
        }

    def bind_tools(
        self,
        tools: Sequence[Any],
        **kwargs: Any,
    ) -> "ToolAwareChatModel":
        """Return a new wrapper with the tools captured. The existing
        tools + kwargs are preserved so a second ``bind_tools`` call
        (e.g. an agent that re-binds after planner filtering) replaces
        the tool list, matching the langchain convention.

        Also forwards the new tools list to the underlying (when the
        underlying carries them on its own kwargs — the
        ``ResilientChatModel`` pattern), so the underlying's per-call
        conversion path sees the latest tools on each invocation."""
        new = ToolAwareChatModel(
            underlying=self._underlying,
            tools=tools,
            tool_kwargs=kwargs,
        )
        # Mirror the new tools onto the underlying if it stores them on
        # ``_kwargs`` (e.g. ``ResilientChatModel``). Without this, the
        # underlying's conversion path keeps using the FIRST bound
        # tool list, ignoring re-binds done through the wrapper.
        underlying_kwargs = getattr(self._underlying, "_kwargs", None)
        if isinstance(underlying_kwargs, dict):
            self._underlying._kwargs = {
                **underlying_kwargs, "tools": list(tools), **kwargs,
            }
        return new

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Non-streaming entry point. When tools are bound, we detour
        through the underlying ``_astream`` so the provider has a chance
        to emit tool_use. Chunks are merged via langchain's standard
        chunk-add path, which is how ``AIMessage.tool_calls`` is
        reconstructed from ``AIMessageChunk.tool_call_chunks``.

        When no tools are bound, we fall back to the underlying
        ``_agenerate`` directly — no behavior change for plain
        chat calls (no chunk-merge overhead).

        Tools conversion is delegated to ``self._underlying``. When the
        underlying is ``ResilientChatModel`` (production path), it picks
        a source, builds the raw provider model, calls
        ``raw.bind_tools(tools)`` for schema conversion, and forwards
        the result on the call kwargs. We do NOT touch
        ``bind_tools`` here so we don't have to assume the underlying
        returns a ``RunnableBinding`` (the wrapper's contract is now
        "tools list is forwarded, underlying handles conversion").
        """
        if not self._tools:
            return await self._underlying._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs,
            )

        accumulated: Optional[AIMessageChunk] = None
        gen_info: dict[str, Any] = {}
        async for chunk in self._underlying._astream(
            messages, stop=stop, run_manager=run_manager, **kwargs,
        ):
            # ``_astream`` yields ``ChatGenerationChunk`` per langchain
            # contract. Unwrap to ``AIMessageChunk`` for accumulation.
            if not isinstance(chunk, ChatGenerationChunk):
                continue
            msg_chunk = chunk.message
            if not isinstance(msg_chunk, AIMessageChunk):
                # Defensive: some providers yield non-AI chunks (e.g.
                # function-calling gateways). Coerce to AI chunk so
                # the accumulator below can merge.
                msg_chunk = AIMessageChunk(content=getattr(msg_chunk, "content", ""))
            if accumulated is None:
                accumulated = msg_chunk
            else:
                accumulated = accumulated + msg_chunk
            if chunk.generation_info:
                gen_info.update(chunk.generation_info)

        if accumulated is None:
            # Provider yielded nothing — surface as an empty AIMessage
            # so call sites don't crash. Empty content is a valid
            # model output.
            final = AIMessage(content="")
        else:
            final = AIMessage(
                content=accumulated.content,
                tool_calls=list(accumulated.tool_calls or []),
                additional_kwargs=dict(accumulated.additional_kwargs or {}),
                response_metadata=dict(accumulated.response_metadata or {}),
                id=accumulated.id or None,
            )

        return ChatResult(
            generations=[ChatGeneration(message=final, generation_info=gen_info or None)],
        )

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        """Streaming entry point. Forwards to ``self._underlying._astream``.

        We do NOT inject ``tools=`` here — the underlying (e.g.
        ``ResilientChatModel``) owns BaseTool → provider-format
        conversion. Injecting raw ``BaseTool`` instances here breaks the
        upstream SDK (Anthropic can't serialize a Pydantic metaclass).
        """
        async for c in self._underlying._astream(
            messages, stop=stop, run_manager=run_manager, **kwargs,
        ):
            yield c

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Sync fallback. LangChain's ``BaseChatModel`` requires this
        abstract method even for async-only chat pipelines. Delegate
        to ``_agenerate`` via a private event loop — same pattern
        ``ResilientChatModel._generate`` uses (see router.py)."""
        import asyncio
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
        if loop.is_running():
            return asyncio.run(self._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs,
            ))
        return loop.run_until_complete(self._agenerate(
            messages, stop=stop, run_manager=run_manager, **kwargs,
        ))


def wrap_tool_aware(underlying: BaseChatModel) -> ToolAwareChatModel:
    """Convenience constructor. Returns a ``ToolAwareChatModel``
    wrapping ``underlying``. The returned model exposes ``bind_tools``
    and ``ainvoke`` (via ``_agenerate``) such that provider tool_use
    emission always works, regardless of whether the provider's
    non-streaming path emits it.

    This is the entry point used by the router (see
    ``app/llm/router.py`` — call site wiring happens there). Tests
    that want a bare ``BaseChatModel`` should use ``underlying``
    directly; production wiring always goes through this wrapper.
    """
    return ToolAwareChatModel(underlying=underlying)
