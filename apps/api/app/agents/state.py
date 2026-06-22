# app/agents/state.py
"""Shared state schema for the Jlmlh agent graphs.

The Jlmlh agent is more than a single ReAct loop: it bounds iteration count,
deduplicates repeated tool calls, and surfaces token usage. Every node in the
graph reads/writes the same ``JlmlhState`` so the bookkeeping stays in one
place.

Reducers
--------
``messages`` uses LangGraph's ``add_messages`` reducer — it appends new
messages and *replaces* a message with the same ``id``. We rely on that
replace-by-id behavior to filter duplicate tool calls in ``should_continue``
(we rewrite the last AI message with only the new calls, keeping its id).

``seen_tool_signatures`` is an append-only list. Each agent→tools transition
appends the signatures it dispatched; the dedup check reads from it.

All other fields are plain values — the node returns the full updated value.
"""
from __future__ import annotations

import hashlib
import json
from typing import Annotated

from langchain_core.messages import BaseMessage
from langgraph.graph import add_messages
from typing_extensions import TypedDict


def tool_signature(name: str, args: dict) -> str:
    """Stable hash of (tool_name, args) for dedup.

    Args are JSON-serialized with sorted keys so {a:1,b:2} and {b:2,a:1} hash
    the same. Long string args are truncated to keep signatures compact and
    avoid bloating the seen-set across a long session.
    """
    payload = {
        "name": name,
        "args": {k: (v if not isinstance(v, str) or len(v) < 200 else v[:200] + "…")
                 for k, v in (args or {}).items()},
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return f"{name}:{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:16]}"


class JlmlhState(TypedDict, total=False):
    """State passed through every node of the chat agent's StateGraph.

    Fields use ``total=False`` so each node can return a partial update — only
    the keys it actually wants to write. ``messages`` is the only one with a
    custom reducer (add_messages); the rest are plain overwrites.
    """

    # Conversation transcript. add_messages handles append + replace-by-id.
    messages: Annotated[list[BaseMessage], add_messages]

    # How many agent→tools cycles the jlmlh has taken on this turn.
    # Reset to 0 at the start of every user turn (in chat_service before
    # invoking the graph). Lets should_terminate force a final answer once
    # we exceed the configured budget.
    step_count: int

    # SHA fingerprints of tool calls already executed this turn. Used by
    # should_terminate to detect agents stuck in a retry loop.
    seen_tool_signatures: list[str]

    # Count of tool executions that returned an error ToolMessage. After a
    # threshold we inject a nudge so the LLM can pivot instead of burning
    # the rest of the budget on the same broken tool.
    error_count: int

    # Trip-wire set by force_finalize so should_continue ENDs the graph
    # after one final-answer attempt, no matter what the LLM emits. Without
    # this a stubborn model could re-emit tool_calls and re-enter the loop
    # forever.
    final_response_attempted: bool

    # Accumulated token usage across every LLM call in this turn. Written by
    # the call_agent node after each invocation; read once at the end so we
    # can persist to the messages row and emit in the SSE done.usage.
    usage_in: int
    usage_out: int

    # Optional RAG plan produced by rag_agent. Plain string for now — a list
    # of step dicts lives in chat_agent's plan_and_execute helper. Kept on
    # state so replanner can rewrite without re-querying memory.
    plan: list[str]
    past_steps: Annotated[list[tuple[str, str]], _past_steps_reducer]

    # --- plan_node fields (tool-selection planner) ----------------------
    # None means the planner did not run or failed — call_agent falls
    # back to binding every available tool. [] means the planner decided
    # no tool is needed (skip_tools). A non-empty list restricts the
    # LLM to that subset of available tools for the first call_agent hop.
    plan_tools: list[str] | None

    # One-sentence explanation from the planner. Not surfaced to SSE
    # today; kept on state so a future UI breadcrumb / debug overlay
    # can show *why* the jlmlh routed a certain way.
    plan_reasoning: str | None

    # Tool metadata handed to plan_node by run_chat_turn. Each entry is
    # ``{name, description, cost_hint}``. Built from the actual tools
    # list so the planner sees exactly what call_agent would have bound
    # without the filter.
    available_tools_meta: list[dict]


def _past_steps_reducer(left: list[tuple[str, str]] | None,
                        right: list[tuple[str, str]] | None) -> list[tuple[str, str]]:
    """Append-only reducer for (step, result) tuples."""
    out = list(left or [])
    if right:
        out.extend(right)
    return out
