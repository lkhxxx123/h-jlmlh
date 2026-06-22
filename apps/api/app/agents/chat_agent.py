# app/agents/chat_agent.py
"""The Jlmlh chat agent — a custom LangGraph StateGraph.

Why custom
----------
LangGraph's ``create_react_agent`` is a one-shot ReAct loop with no opinions
about termination, dedup, or token accounting. To make this a real
"jlmlh" — bounded, observable, recoverable — we need our own graph with:

- ``max_steps`` budget per turn (force a final answer once exceeded)
- Tool-call dedup (LLM retrying the same call in a loop → stuck; we detect
  it and force a final answer)
- Tool-error budget (3 errors → force a final answer so we don't burn the
  whole step budget on a broken tool)
- Token usage accumulation, exposed to chat_service for persistence +
  SSE ``done.usage`` emission

Graph shape
-----------
::

    START → call_agent → should_continue ─┬→ dedup_and_dispatch → call_tools → call_agent
                                          ├→ force_finalize     → call_agent
                                          └→ END

The cycle terminates either when the LLM emits a text-only response
(no tool_calls) or when ``should_continue`` decides to END after a forced
finalize. ``final_response_attempted`` is a one-shot trip-wire that ensures
the LLM gets exactly one chance to answer after the budget is exhausted;
a second tool attempt is short-circuited to END.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Annotated, Any, AsyncIterator, Literal, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from app.agents.factory import load_prompt
from app.agents.state import JlmlhState, tool_signature

logger = logging.getLogger(__name__)


# Default ceilings. Tunable per-request via RunnableConfig["configurable"].
DEFAULT_MAX_STEPS = 8
DEFAULT_MAX_ERRORS = 3

# Hard ceiling on the planner call. Plan output is small (a JSON object
# of tool names) and the model is small, so 10s is generous. Any planner
# call that exceeds this is treated as failure → fall back to all tools.
PLANNER_TIMEOUT_S = 10.0


class ChatJlmlhConfig(TypedDict, total=False):
    """Values passed via RunnableConfig.configurable to every node.

    The graph never reads these directly from a closure — we route them
    through the config so the compiled graph is reusable across requests
    with different LLMs/tools (each request builds a fresh config).
    """
    llm: BaseChatModel
    tools: list[BaseTool]
    system_prompt: str
    max_steps: int
    max_errors: int
    # Thread id for the checkpointer. If unset, no checkpointer is used.
    thread_id: str | None
    # One-line kill switch for the plan_node that runs before call_agent.
    # When False the planner is skipped entirely and the jlmlh behaves
    # like the legacy LLM-first version (bind all tools, no plan cost).
    enable_planner: bool
    # Optional dedicated planner model. When None, plan_node reuses the
    # main ``llm`` (same provider/source path). When provided, the
    # service layer is responsible for constructing it (typically a
    # smaller / cheaper model like Haiku or gpt-4o-mini via
    # ``LLMRouter.build(provider=..., model=...)``).
    planner_llm: BaseChatModel | None


# --- plan_node helpers ---------------------------------------------------

def _last_user_message(messages: list[BaseMessage]) -> str:
    """Return the most recent HumanMessage text. Falls back to the last
    message's text content if no HumanMessage is present (shouldn't
    happen in practice — chat_service always appends one — but planner
    should not crash on a malformed transcript)."""
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            content = m.content
            return content if isinstance(content, str) else str(content)
    if messages:
        last = messages[-1]
        c = getattr(last, "content", "")
        return c if isinstance(c, str) else str(c)
    return ""


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _parse_plan_json(raw: Any) -> dict:
    """Tolerantly parse a planner's JSON output.

    Returns the dict on success. Raises ValueError on anything that
    doesn't look like a usable plan — plan_node treats that as a hard
    failure and falls back to the no-filter path.

    Tolerated quirks (small LLMs do this):
    - Markdown ```json fences around the object.
    - Leading/trailing prose (``"Here is the plan: {...}"``).
    - Single quotes (we don't try to fix that; just hand it to json.loads).
    """
    if raw is None:
        raise ValueError("planner returned None")
    text = raw.content if hasattr(raw, "content") else str(raw)
    if not isinstance(text, str):
        text = str(text)
    text = text.strip()
    if not text:
        raise ValueError("planner returned empty content")

    # Strip a single ```json ... ``` fence if present.
    m = _JSON_FENCE_RE.search(text)
    if m:
        text = m.group(1).strip()

    # Try the whole text first; on failure, try the first {...} block.
    candidates = [text]
    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if 0 <= brace_start < brace_end:
        candidates.append(text[brace_start:brace_end + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ValueError(f"planner output not parseable as JSON object: {text[:200]!r}")


def _resolve_planner_llm(config: RunnableConfig) -> BaseChatModel:
    """Return the LLM to use for the planner call.

    Priority: ``configurable.planner_llm`` if provided (service layer
    built a dedicated lightweight model), else the main ``llm``. The
    shared path means tests only need one fake model and the planner
    inherits the main LLM's resilience (retry / source failover).
    """
    cfg = config["configurable"]
    dedicated = cfg.get("planner_llm")
    if dedicated is not None:
        return dedicated
    return cfg["llm"]


# --- node helpers --------------------------------------------------------

def _extract_usage(response: BaseMessage) -> tuple[int, int]:
    """Pull (prompt_tokens, completion_tokens) out of an LLM response.

    Two locations to check because providers don't agree:
    - ``usage_metadata`` is the LangChain-standard place (langchain-openai /
      langchain-anthropic populate it). Shape: {input_tokens, output_tokens,
      total_tokens}.
    - ``response_metadata.usage`` is the raw provider dict (Anthropic uses
      this on older models). Shape varies: input_tokens/output_tokens, or
      prompt_tokens/completion_tokens, or both.
    """
    in_t = 0
    out_t = 0

    um = getattr(response, "usage_metadata", None) or {}
    in_t += int(um.get("input_tokens", 0) or 0)
    out_t += int(um.get("output_tokens", 0) or 0)

    rm = getattr(response, "response_metadata", None) or {}
    raw = rm.get("usage") or rm.get("token_usage") or {}
    if isinstance(raw, dict):
        in_t += int(raw.get("input_tokens", 0) or raw.get("prompt_tokens", 0) or 0)
        out_t += int(raw.get("output_tokens", 0) or raw.get("completion_tokens", 0) or 0)
    return in_t, out_t


def _is_tool_error(tool_msg: ToolMessage) -> bool:
    """Heuristic: ToolNode serializes tool exceptions as content starting
    with 'Error: ' (or 'ToolException: '). Anything else is a normal result,
    even if the result happens to be a short string that looks like an error.
    """
    c = tool_msg.content
    if isinstance(c, str):
        return c.startswith("Error: ") or c.startswith("ToolException: ")
    if isinstance(c, list):
        # Some providers return content as a list of blocks. Treat any
        # block whose text starts with Error: as an error.
        return any(
            isinstance(b, dict) and str(b.get("text", "")).startswith(("Error:", "ToolException:"))
            for b in c
        )
    return False


# --- nodes ---------------------------------------------------------------

async def plan_node(state: JlmlhState, config: RunnableConfig) -> dict[str, Any]:
    """Decide which (if any) tools the LLM should see on the first hop.

    Runs once per turn, before ``call_agent``. Reads the tool metadata
    the service layer stuffed onto the initial state and asks a
    lightweight model to pick a subset (or to skip tools entirely).

    Failure policy: any error — feature flag off, planner exception,
    JSON parse failure, timeout — returns ``{}`` so ``plan_tools`` stays
    ``None``. ``call_agent`` then falls back to binding every available
    tool (the legacy LLM-first behavior). The planner is best-effort;
    it must never break the main turn.
    """
    cfg = config["configurable"]
    if not cfg.get("enable_planner", True):
        return {}

    available = state.get("available_tools_meta") or []
    if not available:
        # No tools to filter — nothing to plan.
        return {"plan_tools": [], "plan_reasoning": ""}

    user_msg = _last_user_message(state["messages"])
    prompt_text = load_prompt("planner_tool_select")
    tools_listing = "\n".join(
        f"- {t['name']}: {t.get('description', '') or '(no description)'} "
        f"(cost={t.get('cost_hint', 'low')})"
        for t in available
    )
    planner_input = prompt_text.format(
        user_message=user_msg, tools_listing=tools_listing,
    )

    try:
        planner_llm = _resolve_planner_llm(config)
        raw = await asyncio.wait_for(
            planner_llm.ainvoke([HumanMessage(content=planner_input)]),
            timeout=PLANNER_TIMEOUT_S,
        )
        plan = _parse_plan_json(raw)
    except Exception as e:
        logger.warning("planner failed (%s); falling back to all-tools", e)
        return {}

    if plan.get("skip_tools"):
        chosen: list[str] = []
    else:
        allowed = {t["name"] for t in available}
        raw_chosen = plan.get("tools_to_use") or []
        chosen = [n for n in raw_chosen if n in allowed]
        # Hallucination guard: the planner listed tool names but none of
        # them matched anything we actually have. Fall back to the full
        # tool set (plan_tools=None) rather than handing the LLM an
        # empty tool list — an empty list would let the model fabricate
        # an answer from stale training knowledge, which is worse than
        # just letting it see the real tools and pick on its own.
        if raw_chosen and not chosen:
            logger.warning(
                "planner hallucinated tool names %r (allowed=%r); "
                "falling back to all-tools",
                raw_chosen, sorted(allowed),
            )
            return {}

    return {
        "plan_tools": chosen,
        "plan_reasoning": str(plan.get("reasoning", "") or ""),
    }


async def call_agent(state: JlmlhState, config: RunnableConfig) -> dict[str, Any]:
    """Invoke the LLM, return its message, accumulate token usage.

    On a forced-finalize turn we bind an empty tool list so the LLM can't
    emit further tool calls — the request is "give me your final answer,
    period". If it ignores us (some weaker models do), the trip-wire in
    should_continue will END the graph anyway.

    On the *first* hop (no ``final_response_attempted`` yet), tools are
    filtered through the planner's decision if one was made: ``None``
    means no plan / plan failed → bind every tool; ``[]`` means plan
    decided to skip tools → bind none; otherwise bind only the chosen
    subset. Subsequent hops always see the full tool list, because
    once the LLM is mid-conversation it has the conversational context
    to pick the right tool itself.
    """
    cfg = config["configurable"]
    llm: BaseChatModel = cfg["llm"]
    tools: list[BaseTool] = cfg.get("tools", []) or []

    messages: list[BaseMessage] = list(state["messages"])

    if state.get("final_response_attempted"):
        # Post-finalize: no tools, period.
        model = llm.bind_tools([]) if tools else llm
    else:
        if state.get("plan_tools") is None:
            filtered = tools  # planner absent or failed → legacy behavior
        elif not state["plan_tools"]:
            filtered = []     # planner decided no tool is needed
        else:
            chosen = set(state["plan_tools"])
            filtered = [t for t in tools if t.name in chosen]
        model = llm.bind_tools(filtered) if filtered else llm

    response = await model.ainvoke(messages)

    in_t, out_t = _extract_usage(response)
    return {
        "messages": [response],
        "usage_in": (state.get("usage_in", 0) or 0) + in_t,
        "usage_out": (state.get("usage_out", 0) or 0) + out_t,
    }


def should_continue(
    state: JlmlhState, config: RunnableConfig,
) -> Literal["dedup_and_dispatch", "force_finalize", "__end__"]:
    """Route based on the LLM's last message and our budget.

    Returns the *node name* to invoke next (langgraph resolves ``"__end__"``
    to ``END`` automatically).
    """
    if state.get("final_response_attempted"):
        # The LLM already had its one shot after force_finalize. No matter
        # what it produced, we stop now — this prevents an infinite loop
        # where the LLM keeps ignoring the "give your final answer" prompt.
        return END

    last = state["messages"][-1] if state.get("messages") else None
    if not isinstance(last, AIMessage) or not last.tool_calls:
        return END

    cfg = config["configurable"]
    max_steps = int(cfg.get("max_steps", DEFAULT_MAX_STEPS))
    max_errors = int(cfg.get("max_errors", DEFAULT_MAX_ERRORS))

    if (state.get("step_count", 0) or 0) >= max_steps:
        return "force_finalize"
    if (state.get("error_count", 0) or 0) >= max_errors:
        return "force_finalize"

    return "dedup_and_dispatch"


def dedup_and_dispatch(state: JlmlhState, config: RunnableConfig) -> dict[str, Any]:
    """Filter duplicate tool calls and bump the step counter.

    Dedup is signature-based: a tool call is a duplicate if its
    (name, args) hash matches a tool call we've already dispatched this
    turn. The most common cause is the LLM ignoring a tool error and
    re-issuing the same call — without this, we'd burn the rest of the
    step budget on identical calls.

    If *every* tool call is a duplicate, we clear tool_calls entirely so
    call_tools becomes a no-op (no wasteful re-execution of known-failing
    tools), inject a nudge so the LLM summarises from prior results, and
    trip the one-shot final-response wire.
    """
    last = state["messages"][-1]
    if not isinstance(last, AIMessage) or not last.tool_calls:
        # Defensive: should_continue already filtered this case, but if
        # we somehow end up here, just increment and let call_tools
        # produce a no-op.
        return {"step_count": (state.get("step_count", 0) or 0) + 1}

    seen = set(state.get("seen_tool_signatures", []) or [])
    kept: list = []
    dropped: list[str] = []
    new_sigs: list[str] = []
    for tc in last.tool_calls:
        sig = tool_signature(tc["name"], tc.get("args") or {})
        if sig in seen:
            dropped.append(sig)
            continue
        kept.append(tc)
        seen.add(sig)
        new_sigs.append(sig)

    if not kept:
        # All duplicates — clear tool_calls (call_tools becomes a no-op)
        # and nudge the LLM to summarize from prior results. We rewrite
        # the AIMessage with the same id so add_messages replaces it
        # in-place rather than appending.
        new_last = last.model_copy(update={"tool_calls": []})
        nudge = HumanMessage(content=(
            "These tools have already been called this turn and their "
            "results are in the messages above. Based on what you already "
            "know, give your best final answer now. Do not call any more tools."
        ))
        return {
            "messages": [new_last, nudge],
            "final_response_attempted": True,
            "dropped_signatures": dropped,
        }

    # Replace the last AIMessage with one that only carries the kept calls.
    # add_messages reducer replaces by id, so the full message stays in
    # the transcript with its original reasoning text, just with fewer
    # tool_calls attached.
    new_last = last.model_copy(update={"tool_calls": kept})

    return {
        "messages": [new_last],
        "step_count": (state.get("step_count", 0) or 0) + 1,
        "seen_tool_signatures": new_sigs,
        "dropped_signatures": dropped,
    }


async def call_tools(state: JlmlhState, config: RunnableConfig) -> dict[str, Any]:
    """Run ToolNode on the last message, count error responses.

    ToolNode is from langgraph.prebuilt — it handles parallel tool calls
    and exception wrapping. We add a small post-step here: count how
    many returned error ToolMessages so should_continue can break us out
    of the graph when too many tools fail.
    """
    cfg = config["configurable"]
    tools: list[BaseTool] = cfg.get("tools", []) or []
    if not tools:
        return {}

    node = ToolNode(tools)
    result = await node.ainvoke(state, config)

    new_msgs = result.get("messages", []) or []
    error_count = state.get("error_count", 0) or 0
    for m in new_msgs:
        if isinstance(m, ToolMessage) and _is_tool_error(m):
            error_count += 1
    return {**result, "error_count": error_count}


async def force_finalize(state: JlmlhState, config: RunnableConfig) -> dict[str, Any]:
    """Inject a one-shot "give your final answer" prompt and trip the wire.

    Setting ``final_response_attempted`` is what actually stops the loop;
    the appended HumanMessage is for the LLM's benefit, not the graph's.

    We also record *why* we were forced into this branch (max_steps vs
    max_errors) so the chat service can surface it to the UI as a step
    event — without this, the user just sees "force finalize" with no
    explanation of which budget was exceeded.
    """
    cfg = config["configurable"]
    max_steps = int(cfg.get("max_steps", DEFAULT_MAX_STEPS))
    max_errors = int(cfg.get("max_errors", DEFAULT_MAX_ERRORS))

    if (state.get("step_count", 0) or 0) >= max_steps:
        reason = "max_steps"
    elif (state.get("error_count", 0) or 0) >= max_errors:
        reason = "max_errors"
    else:
        reason = "budget_exhausted"

    prompt = HumanMessage(content=(
        "You have used your tool budget for this turn. "
        "Based on what you already know and any tool results above, "
        "give your best final answer to the user now. "
        "Do not call any more tools — just respond in plain text."
    ))
    return {
        "messages": [prompt],
        "final_response_attempted": True,
        "force_finalize_reason": reason,
    }


# --- graph builder -------------------------------------------------------

def build_chat_graph(checkpointer: Any | None = None):
    """Compile and return the jlmlh StateGraph.

    Pass a checkpointer (PostgresSaver in production, MemorySaver in
    tests) to enable state persistence keyed by ``configurable.thread_id``.
    chat_service.py wires the thread_id to the conversation UUID so each
    conversation has its own state.
    """
    builder = StateGraph(JlmlhState)
    builder.add_node("plan_node", plan_node)
    builder.add_node("call_agent", call_agent)
    builder.add_node("dedup_and_dispatch", dedup_and_dispatch)
    builder.add_node("call_tools", call_tools)
    builder.add_node("force_finalize", force_finalize)

    builder.add_edge(START, "plan_node")
    builder.add_edge("plan_node", "call_agent")
    builder.add_conditional_edges(
        "call_agent",
        should_continue,
        {
            "dedup_and_dispatch": "dedup_and_dispatch",
            "force_finalize": "force_finalize",
            END: END,
        },
    )
    builder.add_edge("dedup_and_dispatch", "call_tools")
    builder.add_edge("call_tools", "call_agent")
    builder.add_edge("force_finalize", "call_agent")

    return builder.compile(checkpointer=checkpointer)


# --- turn entry point ----------------------------------------------------

async def run_chat_turn(
    *,
    llm: BaseChatModel,
    tools: list[BaseTool],
    system_prompt: str,
    history: list[BaseMessage],
    user_content: str,
    max_steps: int = DEFAULT_MAX_STEPS,
    max_errors: int = DEFAULT_MAX_ERRORS,
    enable_planner: bool = True,
    planner_llm: BaseChatModel | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Drive one turn of the jlmlh; yield SSE-shaped events.

    Shared entry point used by both ``ChatService.stream_reply``
    (logged-in users) and ``WidgetChatService.stream_reply`` (anonymous
    visitors). Each caller is responsible for picking LLM/tools/system
    prompt from its own data source (template vs widget_agent) and for
    persisting the resulting messages to its own table.

    Event shape — matches the legacy ``ChatService._run_chat_jlmlh``
    contract so existing SSE clients don't need changes:
    - ``{"type": "delta", "text": ...}`` per streamed text chunk.
    - ``{"type": "step", ...}`` per node finish (UI breadcrumb).
    - ``{"type": "tool_call", ...}`` once per kept tool call (after dedup).
    - ``{"type": "tool_result", ...}`` per ToolNode execution result.
    - ``{"type": "error", ...}`` on failure.
    - ``{"type": "done", "message_id": "", "usage": {...}}`` at the end;
      ``message_id`` stays empty so the caller can stamp the canonical
      DB row id before forwarding the event.

    Usage is accumulated by ``call_agent`` into the state and pulled
    off the ``updates`` stream — the final ``done`` carries the running
    total without a second ``ainvoke`` (which would re-run the whole
    graph and block the UI idle state for 20-30s).
    """
    graph = build_chat_graph()
    config = {
        "configurable": {
            "llm": llm,
            "tools": tools,
            "max_steps": max_steps,
            "max_errors": max_errors,
            "enable_planner": enable_planner,
            "planner_llm": planner_llm,
        }
    }
    available_tools_meta = [
        {
            "name": t.name,
            "description": getattr(t, "description", "") or "",
            "cost_hint": "low",
        }
        for t in tools
    ]
    state = build_initial_state(
        system_prompt=system_prompt, history=history, user_content=user_content,
        available_tools_meta=available_tools_meta,
    )

    step_count_seen = 0
    usage_in = 0
    usage_out = 0

    try:
        # stream_mode as a LIST (not a tuple) — langgraph 0.2 silently
        # yields zero chunks when given a tuple. Bitten, noted.
        async for stream_mode, chunk in graph.astream(
            state, config, stream_mode=["messages", "updates"],
        ):
            if stream_mode == "messages":
                msg_chunk, meta = chunk
                # Filter out chunks produced by the planner node — its
                # LLM call yields raw JSON that is internal routing
                # state, not user-visible text. langgraph 0.2's
                # ``messages`` stream captures *every* node's LLM
                # invocation, including plan_node's ainvoke, so we
                # have to discriminate at the metadata level.
                # Without this, the planner's reasoning leaks into
                # chat_service.full_text_parts and ends up persisted
                # as the assistant message content.
                if meta.get("langgraph_node") == "plan_node":
                    continue
                if isinstance(msg_chunk, AIMessageChunk):
                    # AIMessageChunk.content is str | list[str|dict].
                    # Stringify the list-shape so any text block lands in
                    # the SSE delta verbatim. Previously extracted via a
                    # chat_service._extract_text helper that we deleted
                    # during the AgentView refactor — inlined here since
                    # chat_agent.py has no other callers.
                    c = msg_chunk.content
                    if isinstance(c, str):
                        raw = c
                    elif isinstance(c, list):
                        raw = "".join(
                            part if isinstance(part, str) else (part.get("text") or "")
                            for part in c
                        )
                    else:
                        raw = ""
                    if raw:
                        yield {"type": "delta", "text": raw}
            elif stream_mode == "updates":
                for node, state_update in chunk.items():
                    if state_update is None:
                        # langgraph 0.2 emits ``(node, None)`` for nodes
                        # that did not produce a state delta on this
                        # tick — e.g. a passthrough that wrote nothing.
                        # Skip silently rather than crash on ``.get``.
                        continue
                    new_step = state_update.get("step_count")
                    if isinstance(new_step, int):
                        step_count_seen = new_step

                    if node == "plan_node":
                        chosen = state_update.get("plan_tools")
                        if chosen is None:
                            # Planner didn't run or fell back; skip the
                            # breadcrumb so the UI doesn't show a phantom
                            # step the user can't observe.
                            continue
                        yield {
                            "type": "step",
                            "node": "plan_node",
                            "label": "规划工具",
                            "step": 0,
                            "tools": list(chosen),
                            "reasoning": state_update.get("plan_reasoning", ""),
                        }
                    elif node == "call_agent":
                        yield {
                            "type": "step",
                            "node": "call_agent",
                            "label": "LLM 决策",
                            "step": step_count_seen,
                        }
                        in_t = state_update.get("usage_in")
                        out_t = state_update.get("usage_out")
                        if isinstance(in_t, (int, float)):
                            usage_in = int(in_t)
                        if isinstance(out_t, (int, float)):
                            usage_out = int(out_t)
                    elif node == "dedup_and_dispatch":
                        dropped = state_update.get("dropped_signatures") or []
                        new_sigs = state_update.get("seen_tool_signatures") or []
                        is_stuck = bool(state_update.get("final_response_attempted"))
                        yield {
                            "type": "step",
                            "node": "dedup_and_dispatch",
                            "label": "工具去重",
                            "step": step_count_seen,
                            "kept": len(new_sigs),
                            "dropped": len(dropped),
                            "stuck": is_stuck,
                        }
                        for m in (state_update.get("messages") or []):
                            if isinstance(m, AIMessage) and m.tool_calls:
                                for tc in m.tool_calls:
                                    yield {
                                        "type": "tool_call",
                                        "tool": tc.get("name", ""),
                                        "args": tc.get("args", {}),
                                        "call_id": tc.get("id", ""),
                                    }
                    elif node == "call_tools":
                        tool_names = [
                            m.name
                            for m in (state_update.get("messages") or [])
                            if isinstance(m, ToolMessage)
                        ]
                        errors = int(state_update.get("error_count", 0) or 0)
                        yield {
                            "type": "step",
                            "node": "call_tools",
                            "label": "执行工具",
                            "step": step_count_seen,
                            "tools": tool_names,
                            "errors": errors,
                        }
                        for m in (state_update.get("messages") or []):
                            if isinstance(m, ToolMessage):
                                yield {
                                    "type": "tool_result",
                                    "call_id": m.tool_call_id,
                                    "result": m.content,
                                }
                    elif node == "force_finalize":
                        yield {
                            "type": "step",
                            "node": "force_finalize",
                            "label": "强制收尾",
                            "step": step_count_seen,
                            "reason": state_update.get(
                                "force_finalize_reason", "unknown",
                            ),
                        }
    except Exception as e:
        logger.exception("chat jlmlh error")
        yield {"type": "error", "code": "llm_error", "message": str(e)}
        return

    yield {
        "type": "done",
        "message_id": "",  # caller overwrites with the canonical id
        "usage": {"input": usage_in, "output": usage_out},
    }


# --- initial state -------------------------------------------------------

def build_initial_state(
    *,
    system_prompt: str | None,
    history: list[BaseMessage],
    user_content: str,
    available_tools_meta: list[dict] | None = None,
) -> JlmlhState:
    """Assemble the JlmlhState we'll feed to astream.

    History is whatever the service pulled from the messages table
    (already converted to LangChain message types). We add the system
    prompt at the top and the new user message at the bottom.

    ``available_tools_meta`` feeds ``plan_node``; pass ``None`` (or an
    empty list) when the planner is disabled or there are no tools.
    """
    msgs: list[BaseMessage] = []
    if system_prompt:
        msgs.append(SystemMessage(content=system_prompt))
    msgs.extend(history)
    msgs.append(HumanMessage(content=user_content))
    return {
        "messages": msgs,
        "step_count": 0,
        "seen_tool_signatures": [],
        "error_count": 0,
        "final_response_attempted": False,
        "usage_in": 0,
        "usage_out": 0,
        "plan_tools": None,
        "plan_reasoning": None,
        "available_tools_meta": available_tools_meta or [],
    }
