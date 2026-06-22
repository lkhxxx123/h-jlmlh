"""Unit tests for the plan_node tool-selection planner.

The planner runs once per turn before ``call_agent`` and decides which
tools (if any) the LLM should see. Failure must fall back gracefully so
the main turn is never broken — that's the property we hammer here.

We exercise:
- ``_parse_plan_json`` tolerates fences, prose, and rejects garbage.
- ``_last_user_message`` recovers the latest human turn.
- ``plan_node`` happy path: planner returns valid JSON → plan_tools is a
  subset of available.
- ``plan_node`` skip path: skip_tools=true → plan_tools=[].
- ``plan_node`` planner exception → returns {}, plan_tools stays None.
- ``plan_node`` planner invalid JSON → returns {}.
- ``plan_node`` planner invents tool names → those are filtered out.
- ``plan_node`` feature flag off → returns {}.
- ``plan_node`` no available tools → returns plan_tools=[].
- ``call_agent`` applies the plan: chosen subset bound; [] = no tools;
  None = full set; mid-loop hop = full set regardless of plan.
"""
import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from app.agents.chat_agent import (
    _last_user_message,
    _parse_plan_json,
    _resolve_planner_llm,
    build_initial_state,
    call_agent,
    plan_node,
)
from app.agents.state import JlmlhState


# --- _parse_plan_json ----------------------------------------------------


def test_parse_plan_json_pure():
    assert _parse_plan_json('{"tools_to_use": ["a"], "skip_tools": false}') == {
        "tools_to_use": ["a"], "skip_tools": False,
    }


def test_parse_plan_json_with_fence():
    raw = '```json\n{"tools_to_use": ["x"], "skip_tools": true}\n```'
    assert _parse_plan_json(raw) == {"tools_to_use": ["x"], "skip_tools": True}


def test_parse_plan_json_with_prose():
    raw = 'Here is the plan: {"tools_to_use": [], "skip_tools": true} -- hope it helps!'
    assert _parse_plan_json(raw) == {"tools_to_use": [], "skip_tools": True}


def test_parse_plan_json_aimessage_content():
    msg = AIMessage(content='{"tools_to_use": ["t1"], "skip_tools": false}')
    assert _parse_plan_json(msg) == {"tools_to_use": ["t1"], "skip_tools": False}


@pytest.mark.parametrize("bad", [
    "",
    "not json at all",
    "[1, 2, 3]",  # valid JSON but not an object
    '{"unclosed": ',
])
def test_parse_plan_json_rejects_garbage(bad):
    with pytest.raises(ValueError):
        _parse_plan_json(bad)


def test_parse_plan_json_none_raises():
    with pytest.raises(ValueError):
        _parse_plan_json(None)


# --- _last_user_message --------------------------------------------------


def test_last_user_message_returns_latest_human():
    msgs = [HumanMessage(content="first"), AIMessage(content="x"), HumanMessage(content="second")]
    assert _last_user_message(msgs) == "second"


def test_last_user_message_empty():
    assert _last_user_message([]) == ""


def test_last_user_message_no_human_falls_back():
    msgs = [AIMessage(content="only ai")]
    assert _last_user_message(msgs) == "only ai"


# --- _resolve_planner_llm ------------------------------------------------


def test_resolve_planner_llm_prefers_dedicated():
    main = FakeMessagesListChatModel(responses=[AIMessage(content="main")])
    dedicated = FakeMessagesListChatModel(responses=[AIMessage(content="planner")])
    cfg = {"configurable": {"llm": main, "planner_llm": dedicated}}
    assert _resolve_planner_llm(cfg) is dedicated


def test_resolve_planner_llm_falls_back_to_main():
    main = FakeMessagesListChatModel(responses=[AIMessage(content="main")])
    cfg = {"configurable": {"llm": main, "planner_llm": None}}
    assert _resolve_planner_llm(cfg) is main


def test_resolve_planner_llm_missing_key():
    main = FakeMessagesListChatModel(responses=[AIMessage(content="main")])
    cfg = {"configurable": {"llm": main}}
    assert _resolve_planner_llm(cfg) is main


# --- plan_node -----------------------------------------------------------


def _state(tools_meta=None, messages=None) -> JlmlhState:
    """Build a minimal state for plan_node testing."""
    default_tools = [
        {"name": "get_weather", "description": "Look up weather", "cost_hint": "low"},
        {"name": "search_kb", "description": "Search internal KB", "cost_hint": "low"},
        {"name": "web_search", "description": "Web search", "cost_hint": "low"},
    ]
    return {
        "messages": messages or [HumanMessage(content="what's the weather in Paris?")],
        "available_tools_meta": (
            default_tools if tools_meta is None else tools_meta
        ),
        "plan_tools": None,
    }


async def test_plan_node_happy_path_subset():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content=(
        '{"tools_to_use": ["get_weather"], "skip_tools": false, '
        '"reasoning": "user asked about weather"}'
    ))])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out["plan_tools"] == ["get_weather"]
    assert "weather" in out["plan_reasoning"].lower()


async def test_plan_node_skip_tools():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content=(
        '{"tools_to_use": [], "skip_tools": true, "reasoning": "greeting"}'
    ))])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out["plan_tools"] == []
    assert out["plan_reasoning"] == "greeting"


async def test_plan_node_drops_unknown_tool_names():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content=(
        '{"tools_to_use": ["get_weather", "send_email", "delete_account"], '
        '"skip_tools": false, "reasoning": "weather + imagined tools"}'
    ))])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out["plan_tools"] == ["get_weather"]


async def test_plan_node_hallucinated_only_falls_back_to_all_tools():
    """When the planner invents tool names that don't exist anywhere in
    our registry, plan_tools must be ``None`` (not ``[]``) so call_agent
    binds every tool. An empty tool list would let the LLM fabricate an
    answer — see the "what's today's date?" regression."""
    fake = FakeMessagesListChatModel(responses=[AIMessage(content=(
        '{"tools_to_use": ["get_datetime"], "skip_tools": false, '
        '"reasoning": "use get_datetime"}'
    ))])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out == {}  # plan_tools stays None → call_agent binds all tools


async def test_plan_node_invalid_json_falls_back():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content="thinking out loud, no json")])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out == {}  # plan_tools stays None → call_agent binds all tools


async def test_plan_node_planner_exception_falls_back():
    class BoomModel(FakeMessagesListChatModel):
        async def ainvoke(self, *args, **kwargs):
            raise RuntimeError("provider down")

    fake = BoomModel(responses=[])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out == {}


async def test_plan_node_feature_flag_off():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content='{"tools_to_use":["x"]}')])
    cfg = {"configurable": {"llm": fake, "enable_planner": False, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out == {}


async def test_plan_node_no_available_tools():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content='{"tools_to_use":["any"]}')])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(tools_meta=[]), cfg)
    # No tools → no point asking planner, surface empty selection.
    assert out == {"plan_tools": [], "plan_reasoning": ""}


async def test_plan_node_tolerates_markdown_fence():
    fake = FakeMessagesListChatModel(responses=[AIMessage(content=(
        'Sure! Here you go:\n```json\n'
        '{"tools_to_use": ["search_kb"], "skip_tools": false, "reasoning": "kb lookup"}\n'
        '```\nDone.'
    ))])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": fake}}
    out = await plan_node(_state(), cfg)
    assert out["plan_tools"] == ["search_kb"]


async def test_plan_node_uses_main_llm_when_no_dedicated():
    """Default path: planner_llm is None → reuse the main llm."""
    fake = FakeMessagesListChatModel(responses=[AIMessage(content=(
        '{"tools_to_use": ["web_search"], "skip_tools": false, "reasoning": "web"}'
    ))])
    cfg = {"configurable": {"llm": fake, "enable_planner": True, "planner_llm": None}}
    out = await plan_node(_state(), cfg)
    assert out["plan_tools"] == ["web_search"]


# --- call_agent tool filtering ------------------------------------------


class _StubTool:
    """Minimal stand-in for a BaseTool — just needs ``name`` so we can
    observe what call_agent binds without spinning up a real LangChain tool."""
    def __init__(self, name: str) -> None:
        self.name = name


class _SpyModel:
    """Records every bind_tools invocation; mirrors LangChain's behavior
    of returning a wrapper that delegates back to ``ainvoke``."""
    def __init__(self) -> None:
        self.bind_calls: list[list[str]] = []

    def bind_tools(self, tools):
        names = [t.name for t in tools]
        self.bind_calls.append(names)
        wrapper = _SpyBoundModel(names)
        return wrapper

    async def ainvoke(self, msgs):
        return AIMessage(content="ok")


class _SpyBoundModel:
    def __init__(self, bound_names: list[str]) -> None:
        self.bound_names = bound_names

    async def ainvoke(self, msgs):
        return AIMessage(content="ok")


async def test_call_agent_plan_tools_none_binds_all():
    state = {"messages": [HumanMessage(content="x")], "plan_tools": None}
    tools = [_StubTool("a"), _StubTool("b"), _StubTool("c")]

    llm = _SpyModel()
    cfg = {"configurable": {"llm": llm, "tools": tools}}
    out = await call_agent(state, cfg)
    assert llm.bind_calls == [["a", "b", "c"]]
    assert out["messages"][0].content == "ok"


async def test_call_agent_plan_tools_empty_skips_bind_tools():
    """When the planner said 'skip tools', call_agent must NOT call
    ``bind_tools([])`` — some providers error on an empty tool list.
    Instead we hit the bare LLM."""
    state = {"messages": [HumanMessage(content="x")], "plan_tools": []}
    tools = [_StubTool("a"), _StubTool("b")]

    llm = _SpyModel()
    cfg = {"configurable": {"llm": llm, "tools": tools}}
    out = await call_agent(state, cfg)
    assert llm.bind_calls == []  # bind_tools was bypassed
    assert out["messages"][0].content == "ok"


async def test_call_agent_plan_tools_subset_filters():
    state = {"messages": [HumanMessage(content="x")], "plan_tools": ["a", "c"]}
    tools = [_StubTool("a"), _StubTool("b"), _StubTool("c")]

    llm = _SpyModel()
    cfg = {"configurable": {"llm": llm, "tools": tools}}
    out = await call_agent(state, cfg)
    assert llm.bind_calls == [["a", "c"]]


async def test_call_agent_finalize_hop_binds_empty_regardless_of_plan():
    state = {
        "messages": [HumanMessage(content="x")],
        "plan_tools": ["a"],
        "final_response_attempted": True,
    }
    tools = [_StubTool("a"), _StubTool("b")]

    llm = _SpyModel()
    cfg = {"configurable": {"llm": llm, "tools": tools}}
    out = await call_agent(state, cfg)
    # Post-finalize: bind_tools is still called (we need to go through
    # the same code path), but the bound set is empty so the LLM cannot
    # emit any tool calls.
    assert llm.bind_calls == [[]]


async def test_call_agent_no_tools_no_bind_call():
    """When tools=[] in config, call_agent must skip bind_tools entirely
    (some chat models complain about bind_tools([]))."""
    state = {"messages": [HumanMessage(content="x")], "plan_tools": None}

    llm = _SpyModel()
    cfg = {"configurable": {"llm": llm, "tools": []}}
    await call_agent(state, cfg)
    assert llm.bind_calls == []  # never invoked


# --- planner chunk filter (run_chat_turn) -------------------------------

from langchain_core.tools import tool

from app.agents.chat_agent import build_chat_graph, run_chat_turn


@tool
def echo_tool(q: str) -> str:
    """Echo back the input verbatim."""
    return q


async def test_run_chat_turn_does_not_leak_planner_json_into_deltas():
    """Regression: langgraph 0.2's `stream_mode="messages"` captures
    every node's LLM call — including plan_node's ainvoke, which returns
    raw JSON. Without filtering, the planner JSON was being emitted as
    a ``delta`` event and chat_service concatenated it into the persisted
    assistant message content. Verify the filter at chat_agent.py keeps
    planner chunks out of the delta stream."""
    planner = FakeMessagesListChatModel(responses=[
        AIMessage(content='{"tools_to_use": ["echo_tool"], "skip_tools": false, '
                          '"reasoning": "user wants echo"}'),
    ])
    main = FakeMessagesListChatModel(responses=[AIMessage(content="real answer")])
    events = []
    async for ev in run_chat_turn(
        llm=main, tools=[echo_tool], system_prompt="sys",
        history=[], user_content="echo hi",
        planner_llm=planner,
    ):
        events.append(ev)

    deltas = [e["text"] for e in events if e["type"] == "delta"]
    joined = "".join(deltas)
    # Planner JSON must not appear in the user-visible delta stream.
    assert '"tools_to_use"' not in joined
    assert '"skip_tools"' not in joined
    assert "echo hi" not in joined  # main LLM echoed its own content, not user text


async def test_run_chat_turn_emits_plan_node_step_breadcrumb():
    """The planner's chosen tools surface as a step event (breadcrumb in
    the UI) but never as a text delta."""
    planner = FakeMessagesListChatModel(responses=[
        AIMessage(content='{"tools_to_use": ["echo_tool"], "skip_tools": false, '
                          '"reasoning": "echo"}'),
    ])
    main = FakeMessagesListChatModel(responses=[AIMessage(content="ok")])
    events = []
    async for ev in run_chat_turn(
        llm=main, tools=[echo_tool], system_prompt="sys",
        history=[], user_content="echo hi", planner_llm=planner,
    ):
        events.append(ev)
    plan_steps = [e for e in events if e["type"] == "step" and e.get("node") == "plan_node"]
    assert len(plan_steps) == 1
    assert plan_steps[0]["tools"] == ["echo_tool"]
    assert plan_steps[0]["reasoning"] == "echo"


# --- build_initial_state -------------------------------------------------


def test_build_initial_state_seeds_planner_fields():
    state = build_initial_state(
        system_prompt="sys", history=[], user_content="hi",
        available_tools_meta=[{"name": "x", "description": "d", "cost_hint": "low"}],
    )
    assert state["plan_tools"] is None
    assert state["plan_reasoning"] is None
    assert state["available_tools_meta"] == [
        {"name": "x", "description": "d", "cost_hint": "low"}
    ]
    # Existing fields untouched
    assert state["step_count"] == 0
    assert state["final_response_attempted"] is False