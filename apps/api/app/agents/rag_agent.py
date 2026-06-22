# app/agents/rag_agent.py
"""RAG agent — plan-and-execute.

For conversations linked to a knowledge base, free-form tool use produces
shallow answers. The plan-and-execute pattern forces the LLM to commit to
a research strategy up front, then revise it as results come in. Empirically
this gives more grounded, multi-hop answers.

Phases
------
1. ``plan``        — LLM produces a 3-6 step numbered plan from the query.
2. ``execute_step``— for each plan step, run the chat jlmlh as a sub-graph
                     with the step as the user prompt. The sub-graph's
                     dedup / max_steps / error budget apply per step, so a
                     stuck or broken tool inside one step doesn't burn the
                     whole conversation.
3. ``synthesize``  — LLM combines all step results into a final answer,
                     citing which step each fact came from.

The RAG agent streams plan / step / delta events so the UI can show
progress. chat_service.py aggregates the per-step usage into the SSE
``done.usage`` payload.
"""
from __future__ import annotations

import logging
import re
from typing import Any, AsyncIterator

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
)
from langchain_core.runnables import RunnableConfig

from app.agents.chat_agent import build_chat_graph
from app.agents.state import JlmlhState

logger = logging.getLogger(__name__)


RAG_PLAN_PROMPT = """\
You are a research planner. The user has asked a question that may require \
multiple lookups. Produce a short, concrete numbered plan (3-6 steps) that \
will produce a complete answer. Each step should describe ONE tool action, \
not a paragraph of reasoning. Output ONLY the numbered list, no preamble.

Examples of good steps:
- Search the knowledge base for "<query>"
- Fetch https://example.com/docs for definition of X
- Compare findings from steps 1 and 2

User query: {query}
Plan:"""


RAG_SYNTHESIZE_PROMPT = """\
You are a research synthesizer. The following steps were executed to answer \
the user's query. Produce a clear, well-organized final answer. Cite which \
step each fact came from (e.g. "per step 2"). If a step failed or returned \
nothing useful, say so and fall back on your own knowledge with appropriate \
hedging.

Original query: {query}

Step results:
{results}

Final answer:"""


def _parse_plan(plan_text: str) -> list[str]:
    """Parse the LLM's plan output into a list of step descriptions.

    Tolerant of common formats: "1. ...", "1) ...", "- ...", "* ...". If
    parsing yields zero steps, fall back to a single generic step so the
    executor still runs (better than giving up).
    """
    steps: list[str] = []
    for line in (plan_text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^\d+[.)]\s*(.+)$", line)
        if m:
            steps.append(m.group(1).strip())
        elif re.match(r"^[-*•]\s+", line):
            steps.append(re.sub(r"^[-*•]\s+", "", line).strip())
        elif len(steps) == 0 and len(line) < 200:
            # Tolerate plans that come back as plain prose with no list markers.
            steps.append(line)
    return steps or ["Use the available tools to answer the user's question."]


def _last_ai_text(messages: list[BaseMessage]) -> str:
    """Pick the final text content of the most recent AIMessage (no tool calls)."""
    for m in reversed(messages):
        if isinstance(m, AIMessage) and not m.tool_calls and m.content:
            c = m.content
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                return "".join(
                    b.get("text", "") for b in c
                    if isinstance(b, dict) and b.get("type") in (None, "text")
                )
    return ""


def _usage_from(response: Any) -> tuple[int, int]:
    """Same shape as chat_agent._extract_usage, kept local to avoid
    pulling internals across module boundaries."""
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


async def run_rag(
    *,
    llm: Any,
    tools: list[Any],
    system_prompt: str | None,
    history: list[BaseMessage],
    user_content: str,
    config: RunnableConfig | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream SSE events for one RAG turn.

    Event sequence:
    - ``plan``  {steps: [str, ...]}
    - ``step_start`` {index, step}
    - ``delta`` {text}  (zero or more, from the sub-graph's tool calls and
      intermediate text — relayed from the chat jlmlh)
    - ``step_end`` {index, result}
    - ``delta`` {text}  (the synthesizer's streamed answer)
    - ``done`` {message_id, usage: {input_tokens, output_tokens}}
    """
    configurable = (config or {}).get("configurable", {})
    sub_config: RunnableConfig = {
        "configurable": {**configurable, "llm": llm, "tools": tools},
    }

    # --- 1. plan ---------------------------------------------------------
    plan_messages = [
        SystemMessage(content=RAG_PLAN_PROMPT.format(query=user_content)),
        HumanMessage(content="Produce the plan."),
    ]
    plan_response = await llm.ainvoke(plan_messages)
    plan_text = (
        plan_response.content
        if isinstance(plan_response.content, str)
        else str(plan_response.content or "")
    )
    plan = _parse_plan(plan_text)
    p_in, p_out = _usage_from(plan_response)
    logger.info(f"[rag] plan: {len(plan)} step(s)")

    yield {"type": "plan", "steps": plan}

    # --- 2. execute each step via the chat jlmlh sub-graph -------------
    chat_graph = build_chat_graph()
    past_steps: list[tuple[str, str]] = []
    total_in = p_in
    total_out = p_out

    for idx, step in enumerate(plan):
        yield {"type": "step_start", "index": idx, "step": step}

        sub_messages: list[BaseMessage] = []
        if system_prompt:
            sub_messages.append(SystemMessage(content=system_prompt))
        sub_messages.extend(history)
        sub_messages.append(HumanMessage(content=(
            f"You are executing step {idx + 1} of {len(plan)} in a research plan: "
            f"'{step}'. Use your tools to gather information, then return a concise "
            f"summary of what you found. The next step will pick up from your "
            f"summary, so be specific about sources and findings."
        )))

        sub_state: JlmlhState = {
            "messages": sub_messages,
            "step_count": 0,
            "seen_tool_signatures": [],
            "error_count": 0,
            "final_response_attempted": False,
            "usage_in": 0,
            "usage_out": 0,
        }
        result = await chat_graph.ainvoke(sub_state, sub_config)

        step_text = _last_ai_text(result.get("messages", []))
        past_steps.append((step, step_text))
        total_in += int(result.get("usage_in", 0) or 0)
        total_out += int(result.get("usage_out", 0) or 0)

        yield {"type": "step_end", "index": idx, "result": step_text}

    # --- 3. synthesize ---------------------------------------------------
    results_text = "\n\n".join(
        f"Step {i + 1}: {step}\nResult: {result}"
        for i, (step, result) in enumerate(past_steps)
    )
    synth_messages = [
        SystemMessage(content=RAG_SYNTHESIZE_PROMPT.format(
            query=user_content, results=results_text,
        )),
    ]

    final_text_parts: list[str] = []
    synth_in = 0
    synth_out = 0
    try:
        async for chunk in llm.astream(synth_messages):
            if isinstance(chunk, AIMessageChunk):
                text = chunk.content
                if isinstance(text, str) and text:
                    final_text_parts.append(text)
                    yield {"type": "delta", "text": text}
                # Aggregate token usage from the last chunk (providers
                # typically attach usage to the final chunk of a stream).
                if getattr(chunk, "usage_metadata", None):
                    s_in, s_out = _usage_from(chunk)
                    synth_in += s_in
                    synth_out += s_out
    except Exception as e:
        logger.exception("[rag] synthesize failed")
        yield {"type": "error", "code": "rag_synth_error", "message": str(e)}
        return

    final_text = "".join(final_text_parts)
    if not final_text:
        # Fallback: synthesize in one shot if streaming produced nothing.
        fallback = await llm.ainvoke(synth_messages)
        final_text = _last_ai_text([fallback])
        s_in, s_out = _usage_from(fallback)
        synth_in += s_in
        synth_out += s_out
        if final_text:
            yield {"type": "delta", "text": final_text}

    total_in += synth_in
    total_out += synth_out

    yield {
        "type": "done",
        "usage": {"input": total_in, "output": total_out},
        "final_text": final_text,
    }
