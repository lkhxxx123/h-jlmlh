"""Unit tests for ``app.llm.tool_aware.ToolAwareChatModel``.

The wrapper is the single chokepoint that makes ``bind_tools`` work on
providers whose non-streaming path skips tool_use emission (e.g.
``MiniMax-M3``). It must:

- Pass through plain calls (no tools bound) to the underlying model
  unchanged.
- When tools are bound, route ``_agenerate`` through the underlying
  ``_astream`` so the provider actually emits tool_use blocks, then
  merge chunks into a single ``AIMessage`` whose ``tool_calls`` is
  populated.
- Forward ``_astream`` verbatim, both with and without tools.
- Preserve provider-format kwargs that ``bind_tools`` injects (the
  ``tools=[…]`` kwarg that the underlying SDK expects on the request
  body).

We exercise this with a fake chat model that emulates the M3
behavior: ``_agenerate`` returns plain text (no tool_use), but
``_astream`` yields a tool_use block. This is the exact pattern we
hit in production.
"""
from __future__ import annotations

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import tool

from app.llm.tool_aware import ToolAwareChatModel, wrap_tool_aware


# --- test fixtures --------------------------------------------------------


class _FakeM3LikeChatModel(BaseChatModel):
    """Emulates the ``MiniMax-M3``-on-``/anthropic`` quirk:

    - ``_agenerate`` (non-streaming) returns plain text and emits no
      tool_use blocks, even when tools are bound. (langgraph's
      ``call_agent`` would see ``tool_calls=[]`` and route to END.)
    - ``_astream`` (streaming) yields the tool_use block correctly,
      so callers using streaming see the right ``tool_calls``.

    Tools are bound via ``bind_tools`` (returns a RunnableBinding);
    the binding's ``kwargs['tools']`` carries the provider-format
    tool list.

    Captures: every ``_agenerate`` / ``_astream`` call records the
    kwargs it received, so we can verify the wrapper didn't lose
    ``tools=`` on the way through.
    """

    # Pydantic v2 disallows setting unknown attributes on
    # BaseChatModel. ``PrivateAttr`` opts the field out of the model
    # schema so we can stash the call-record list as a real instance
    # attribute. Private attrs must be sunder-named (`_name`).
    from pydantic import PrivateAttr

    _agenerate_calls: list[dict] = PrivateAttr(default_factory=list)
    _astream_calls: list[dict] = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fake-m3-like"

    def bind_tools(self, tools, **kwargs):  # type: ignore[override]
        from langchain_core.runnables import RunnableBinding
        # The real langchain providers format tools here. We don't
        # need to: just stash the raw list in kwargs so we can assert
        # the wrapper passed it through to the underlying stream.
        new_kwargs = {**kwargs, "tools": list(tools)}
        return RunnableBinding(bound=self, kwargs=new_kwargs)

    async def _agenerate(
        self, messages, stop=None, run_manager=None, **kwargs,
    ) -> ChatResult:
        self._agenerate_calls.append({"kwargs": dict(kwargs)})
        return ChatResult(
            generations=[ChatGeneration(
                message=AIMessage(content="(non-streaming) sorry, I can't help"),
            )],
        )

    async def _astream(
        self, messages, stop=None, run_manager=None, **kwargs,
    ):
        self._astream_calls.append({"kwargs": dict(kwargs)})
        # Yield a tool_use chunk + a tool input chunk, mirroring what
        # langchain-anthropic does on the streaming path for M3.
        # ``tool_call_chunks`` is the field langchain's chunk
        # aggregator reads to build ``tool_calls``; ``content`` is
        # also set (real providers include the raw content block)
        # but the chunk-merge logic only walks ``tool_call_chunks``.
        c1 = ChatGenerationChunk(
            message=AIMessageChunk(
                content="",
                tool_call_chunks=[{
                    "name": "get_weather",
                    "args": "",
                    "id": "call_abc123",
                    "index": 0,
                    "type": "tool_call_chunk",
                }],
            ),
            generation_info={"model": "fake-m3"},
        )
        yield c1
        c2 = ChatGenerationChunk(
            message=AIMessageChunk(
                content="",
                tool_call_chunks=[{
                    "name": None,
                    "args": '{"city": "长沙"}',
                    "id": None,
                    "index": 0,
                    "type": "tool_call_chunk",
                }],
            ),
        )
        yield c2

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        # Sync fallback (langchain's BaseChatModel requires it). Not
        # exercised by async callers in the chat pipeline.
        raise NotImplementedError


@tool
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"sunny, 25C in {city}"


# --- no-tools bound: pass-through behavior --------------------------------


@pytest.mark.asyncio
async def test_agenerate_no_tools_passes_through_underlying():
    """Without tools, the wrapper must not detour through streaming.

    The underlying's ``_agenerate`` returns the plain text. We assert
    only ``_agenerate`` was called (not ``_astream``) — streaming
    would be wasteful and risks behavior change for plain chat.
    """
    inner = _FakeM3LikeChatModel()
    wrapped = wrap_tool_aware(inner)
    result = await wrapped.ainvoke([HumanMessage(content="hi")])
    assert isinstance(result, AIMessage)
    assert "sorry" in result.content
    assert len(inner._agenerate_calls) == 1
    assert len(inner._astream_calls) == 0


@pytest.mark.asyncio
async def test_astream_no_tools_forwards_to_underlying():
    """Plain streaming passthrough when no tools are bound."""
    inner = _FakeM3LikeChatModel()
    wrapped = wrap_tool_aware(inner)
    chunks = []
    async for c in wrapped.astream([HumanMessage(content="hi")]):
        chunks.append(c)
    assert len(chunks) == 2  # mirrors fake's two yields
    assert len(inner._astream_calls) == 1
    assert len(inner._agenerate_calls) == 0


# --- tools bound: stream-detour behavior ---------------------------------


@pytest.mark.asyncio
async def test_agenerate_with_tools_detours_to_streaming():
    """When tools are bound, ``_agenerate`` MUST go through the
    underlying ``_astream`` so the provider emits tool_use. The fake
    only emits tool_use on the streaming path — if the wrapper took
    the non-streaming path the resulting AIMessage would have
    ``tool_calls=[]``."""
    inner = _FakeM3LikeChatModel()
    wrapped = wrap_tool_aware(inner)
    bound = wrapped.bind_tools([get_weather])
    result = await bound.ainvoke([HumanMessage(content="长沙今天多少度?")])
    assert isinstance(result, AIMessage)
    assert len(inner._astream_calls) == 1, "wrapper should have detoured to streaming"
    assert len(inner._agenerate_calls) == 0, "wrapper must NOT call non-streaming path when tools are bound"
    # tool_calls must be populated from the merged chunks.
    assert result.tool_calls, f"expected tool_calls, got {result.tool_calls}"
    tc = result.tool_calls[0]
    assert tc["name"] == "get_weather"
    assert tc["args"] == {"city": "长沙"}
    assert tc["id"] == "call_abc123"


@pytest.mark.asyncio
async def test_agenerate_with_tools_threads_tools_kwarg():
    """The provider-format ``tools=`` kwarg must reach the underlying
    raw model — without it, the upstream LLM receives no schema and
    refuses to emit tool_use.

    Tool-schema conversion is owned by the underlying (which has the
    provider-specific ``bind_tools`` that knows the schema). The
    wrapper itself does NOT convert; it only forces the stream-detour.
    The raw model still receives ``tools=`` because the underlying's
    call path runs ``bind_tools(...)`` and threads the result through
    kwargs before hitting the raw ``_astream``.

    We test the full path by routing through a stub ``ResilientChatModel``
    that delegates ``_build_underlying`` to our fake."""
    inner = _FakeM3LikeChatModel()
    from app.llm.router import ResilientChatModel
    from app.llm.router import LLMRouter
    router = LLMRouter.__new__(LLMRouter)
    router._session = None
    router._llm_factory = None
    router._max_attempts = 1
    router._alpha = 1
    class _StubResilient(ResilientChatModel):
        def __init__(self):
            super().__init__(
                router=router, provider="anthropic",
                model_name="fake-m3", kwargs={},
            )
        def _build_underlying(self, source):
            return inner
        async def _pick_for_attempt(self, selector, attempted_ids):
            class _StubSource:
                id = "stub"; name = "stub"
                failure_count = 0; circuit_open_until = None
            return _StubSource()
    from app.llm.router import SourceSelector
    async def _noop(self, *a, **kw): pass
    SourceSelector.record_success = _noop
    SourceSelector.record_failure = _noop

    r = _StubResilient()
    bound = r.bind_tools([get_weather])
    await bound.ainvoke([HumanMessage(content="hi")])
    assert len(inner._astream_calls) == 1
    call_kwargs = inner._astream_calls[0]["kwargs"]
    assert "tools" in call_kwargs, f"tools kwarg dropped: {call_kwargs}"
    assert len(call_kwargs["tools"]) == 1
    # The fake's bind_tools puts the raw list in kwargs["tools"].
    # Real langchain providers (anthropic/openai) put provider-format
    # dicts. Either way, the kwarg is present and non-empty.


@pytest.mark.asyncio
async def test_astream_with_tools_forwards_to_underlying_with_tools():
    """When tools are bound AND the caller uses streaming directly
    (the chat SSE path), the wrapper must still thread the tools
    kwarg through to the underlying raw stream. Without this, the
    user's UI would see partial streaming text but no tool_call event.

    Same architecture note as ``test_agenerate_with_tools_threads_tools_kwarg``:
    conversion happens in the underlying (ResilientChatModel → raw
    bind_tools), not in the wrapper."""
    inner = _FakeM3LikeChatModel()
    from app.llm.router import ResilientChatModel
    from app.llm.router import LLMRouter
    router = LLMRouter.__new__(LLMRouter)
    router._session = None
    router._llm_factory = None
    router._max_attempts = 1
    router._alpha = 1
    class _StubResilient(ResilientChatModel):
        def __init__(self):
            super().__init__(
                router=router, provider="anthropic",
                model_name="fake-m3", kwargs={},
            )
        def _build_underlying(self, source):
            return inner
        async def _pick_for_attempt(self, selector, attempted_ids):
            class _StubSource:
                id = "stub"; name = "stub"
                failure_count = 0; circuit_open_until = None
            return _StubSource()
    from app.llm.router import SourceSelector
    async def _noop(self, *a, **kw): pass
    SourceSelector.record_success = _noop
    SourceSelector.record_failure = _noop

    r = _StubResilient()
    bound = r.bind_tools([get_weather])
    chunks = []
    async for c in bound.astream([HumanMessage(content="hi")]):
        chunks.append(c)
    assert len(inner._astream_calls) == 1
    assert "tools" in inner._astream_calls[0]["kwargs"]
    # LangChain's BaseChatModel.astream yields ``BaseMessage`` chunks
    # directly (langchain unwraps the ChatGenerationChunk). The
    # chat-agent SSE consumer reads ``tool_call_chunks`` off each
    # chunk to emit the per-step tool_call event — the fake's chunks
    # should have made it through unchanged.
    assert any(
        getattr(c, "tool_call_chunks", None) for c in chunks
    )


@pytest.mark.asyncio
async def test_agenerate_with_tools_empty_stream_yields_empty_aimessage():
    """Defensive: if the underlying stream yields nothing (e.g. an
    upstream timeout that swallowed a chunk), the wrapper must still
    return a valid ``ChatResult`` with an ``AIMessage`` — not raise.
    Empty content is a valid model output and the jlmlh has a
    safety net for that."""
    class _EmptyStream(BaseChatModel):
        from pydantic import PrivateAttr

        @property
        def _llm_type(self) -> str:
            return "empty"

        def bind_tools(self, tools, **kwargs):
            from langchain_core.runnables import RunnableBinding
            return RunnableBinding(bound=self, kwargs={**kwargs, "tools": list(tools)})

        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="x"))])

        async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
            return
            yield  # unreachable, makes this an async generator

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            raise NotImplementedError

    inner = _EmptyStream()
    wrapped = wrap_tool_aware(inner)
    bound = wrapped.bind_tools([get_weather])
    result = await bound.ainvoke([HumanMessage(content="hi")])
    assert isinstance(result, AIMessage)
    assert result.tool_calls == []


@pytest.mark.asyncio
async def test_bind_tools_twice_replaces_tool_list():
    """Re-binding (e.g. the planner filters tools then the agent
    re-binds with the filtered subset) must replace, not append.

    Routed through a stub ``ResilientChatModel`` so the conversion
    path is exercised — the wrapper alone doesn't touch tools."""
    @tool
    def get_time() -> str:
        """Get the current time."""
        return "12:00"

    inner = _FakeM3LikeChatModel()
    from app.llm.router import ResilientChatModel
    from app.llm.router import LLMRouter
    router = LLMRouter.__new__(LLMRouter)
    router._session = None
    router._llm_factory = None
    router._max_attempts = 1
    router._alpha = 1
    class _StubResilient(ResilientChatModel):
        def __init__(self):
            super().__init__(
                router=router, provider="anthropic",
                model_name="fake-m3", kwargs={},
            )
        def _build_underlying(self, source):
            return inner
        async def _pick_for_attempt(self, selector, attempted_ids):
            class _StubSource:
                id = "stub"; name = "stub"
                failure_count = 0; circuit_open_until = None
            return _StubSource()
    from app.llm.router import SourceSelector
    async def _noop(self, *a, **kw): pass
    SourceSelector.record_success = _noop
    SourceSelector.record_failure = _noop

    r = _StubResilient()
    bound = r.bind_tools([get_weather])
    bound2 = bound.bind_tools([get_time])
    await bound2.ainvoke([HumanMessage(content="hi")])
    tools_kw = inner._astream_calls[0]["kwargs"]["tools"]
    assert len(tools_kw) == 1
    # The fake's bind_tools stores the raw tool, so the only entry
    # is get_time — proves replacement, not append.
    assert tools_kw[0].name == "get_time"


# --- ResilientChatModel integration: bind_tools → stream-detour ---------


@pytest.mark.asyncio
async def test_resilient_bind_tools_returns_tool_aware_wrapper():
    """Regression test for the e2e bug fixed in commit (this).

    ``ResilientChatModel.bind_tools(tools)`` MUST return a
    ``ToolAwareChatModel`` wrapping the ``ResilientChatModel`` itself —
    not a new ``ResilientChatModel`` with tools stashed in kwargs.

    Why: when langgraph's ``call_agent`` calls
    ``llm.bind_tools(filtered).ainvoke(messages)``, the object it holds
    is the BIND result. If the BIND result is a ``ResilientChatModel``,
    its ``_agenerate`` directly calls ``raw._agenerate`` (the M3
    non-streaming path that skips ``tool_use``). Only when the BIND
    result is a ``ToolAwareChatModel`` does the stream-detour fire and
    ``tool_calls`` get populated correctly.
    """
    from app.llm.router import ResilientChatModel

    inner = _FakeM3LikeChatModel()

    # Patch ``_build_underlying`` so the retry loop uses our fake
    # without going to the DB. We only need ``_astream`` to fire.
    class _StubResilient(ResilientChatModel):
        def __init__(self):
            # Use a dummy router — we'll bypass the source picker via
            # ``_pick_for_attempt`` so the router's session is never
            # touched.
            from app.llm.router import LLMRouter
            router = LLMRouter.__new__(LLMRouter)
            router._session = None
            router._llm_factory = None
            router._max_attempts = 1
            router._alpha = 1
            super().__init__(
                router=router, provider="anthropic",
                model_name="fake-m3", kwargs={},
            )
        def _build_underlying(self, source):
            return inner
        async def _pick_for_attempt(self, selector, attempted_ids):
            # Skip DB-backed selector entirely. Return a fake source
            # whose only purpose is to flow through ``_build_underlying``.
            class _StubSource:
                id = "stub"
                name = "stub"
                failure_count = 0
                circuit_open_until = None
            return _StubSource()

    r = _StubResilient()
    # Stub selector calls (record_success / record_failure) since
    # the stub source above doesn't have a real DB-backed state.
    from app.llm.router import SourceSelector
    async def _noop_record(self, *a, **kw): pass
    SourceSelector.record_success = _noop_record
    SourceSelector.record_failure = _noop_record

    bound = r.bind_tools([get_weather])
    from app.llm.tool_aware import ToolAwareChatModel
    assert isinstance(bound, ToolAwareChatModel), (
        "bind_tools must return ToolAwareChatModel so ainvoke routes "
        "through the stream-detour when tools are bound"
    )
    # Sanity: invoking ainvoke must NOT call inner._agenerate (M3 path).
    inner._agenerate_calls.clear()
    inner._astream_calls.clear()
    result = await bound.ainvoke([HumanMessage(content="hi")])
    assert len(inner._astream_calls) == 1, "ainvoke must detour through stream"
    assert len(inner._agenerate_calls) == 0, "ainvoke must NOT take non-streaming path"
    assert result.tool_calls, "tool_calls must be populated from merged chunks"
    assert result.tool_calls[0]["name"] == "get_weather"
