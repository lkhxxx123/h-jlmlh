"""Unit tests for ``_stream_reply_core``'s persist gate.

The share-link chat flow (public_chat_service) passes
``persist=wa.history_enabled`` so admins can disable conversation
recording on a per-agent basis. When ``persist=False`` the function
must:
- skip the user-message write,
- skip the history load (LLM gets only the current user message),
- skip the assistant-message write,
- still emit ``meta`` / ``delta`` / ``done`` events so the visitor
  sees a normal response.

The default path (persist=True) must keep writing both messages and
loading prior history — regression cover for the embed flow which
never passes the flag.

We monkey-patch ``run_chat_turn`` (the full chat jlmlh) with a
minimal async generator that yields the event sequence the real
jlmlh would emit. This keeps the test focused on the persist gate
without dragging the planner / agent / MCP loader into scope.
"""
import uuid
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

from app.models.widget_agent import WidgetAgent
from app.models.widget_message import WidgetMessage
from app.models.widget_session import WidgetSession
from app.services import widget_chat_service
from app.services.widget_chat_service import _stream_reply_core


class _StubLLM:
    """Minimal stand-in for the chat-model object. ``_stream_reply_core``
    only hands it to ``run_chat_turn`` (which is also stubbed), so
    ``ainvoke`` / ``stream`` are never called. ``None`` would also work
    but a real object keeps the call sites type-checkable."""

    async def ainvoke(self, *a, **kw):
        raise AssertionError("StubLLM.ainvoke should not be reached — run_chat_turn is stubbed")

    async def stream(self, *a, **kw):
        raise AssertionError("StubLLM.stream should not be reached — run_chat_turn is stubbed")
        yield  # pragma: no cover — keeps this an async generator


class _StubRouter:
    """Stand-in for ``LLMRouter`` — the function only passes it through
    to LLM-loading helpers that we monkey-patch out."""


@pytest_asyncio.fixture
async def agent_with_history(db_session):
    """Seed: an enabled agent + a session that already has one prior
    user message. The prior message is what the history loader would
    pick up under ``persist=True``; the assertions below confirm the
    loader is bypassed when ``persist=False``.

    Name is randomized so tests against a real PG (with unique
    constraint on ``widget_agents.name``) can run repeatedly without
    cleanup between runs.
    """
    name = f"ephemeral-test-{uuid.uuid4().hex[:8]}"
    a = WidgetAgent(
        name=name, enabled=True, history_enabled=False,
    )
    db_session.add(a)
    await db_session.flush()
    sess = WidgetSession(
        widget_agent_id=a.id, visitor_id="v1",
        title="t", is_default=True,
    )
    db_session.add(sess)
    await db_session.flush()
    prior = WidgetMessage(
        widget_session_id=sess.id, role="user", content="earlier turn",
    )
    db_session.add(prior)
    await db_session.commit()
    # ``build_widget_agent_view`` reads ``wa.knowledge_base`` and
    # ``wa.llm_sources`` inside the jlmlh. Eager-load them so the
    # access happens on the writer's connection (where the
    # ``expire_on_commit=False`` semantics still apply) instead of
    # triggering a lazy load after the test starts a new operation.
    await db_session.refresh(a, attribute_names=["knowledge_base", "llm_sources"])
    yield a, sess
    # Best-effort cleanup so a re-run of the file against the same DB
    # doesn't leave rows behind (the agent is the only new resource
    # here — sessions/messages cascade).
    await db_session.execute(delete(WidgetAgent).where(WidgetAgent.id == a.id))
    await db_session.commit()


@pytest.fixture
def stubbed_jlmlh(monkeypatch):
    """Replace ``run_chat_turn`` with a minimal async generator that
    yields the event sequence the real jlmlh would emit. Captures
    the ``history`` and ``user_content`` arguments for assertions."""
    captured: dict = {"history": [], "user_content": []}

    async def _stub_run_chat_turn(
        llm, tools, system_prompt, history, user_content, **kw,
    ):
        captured["history"].append(list(history))
        captured["user_content"].append(user_content)
        yield {"type": "delta", "text": "ok"}
        yield {"type": "done", "usage": {"input": 0, "output": 0}}

    # ``run_chat_turn`` is imported into widget_chat_service's module
    # namespace, so patching the symbol there intercepts the call.
    monkeypatch.setattr(widget_chat_service, "run_chat_turn", _stub_run_chat_turn)

    # ``_pick_widget_llm`` reaches into ``router._session`` and the
    # real LLM registry. Stub it to return a no-op model so we never
    # touch a real provider (or a real StubRouter attribute set).
    async def _stub_pick_widget_llm(router, view):
        return _StubLLM(), "stub-model"

    monkeypatch.setattr(widget_chat_service, "_pick_widget_llm", _stub_pick_widget_llm)
    return captured


async def _count_messages(db_session, session_id) -> int:
    return await db_session.scalar(
        select(func.count(WidgetMessage.id)).where(
            WidgetMessage.widget_session_id == session_id,
        )
    )


async def _collect_events(db_session, agent, sess, persist=None):
    events = []
    kwargs = {} if persist is None else {"persist": persist}
    async for ev in _stream_reply_core(
        db_session, _StubRouter(), sess, agent, "new turn", **kwargs,
    ):
        events.append(ev)
    return events


async def test_persist_false_writes_no_messages(db_session, agent_with_history, stubbed_jlmlh):
    """The headline contract: with persist=False, the DB has exactly
    the seeded prior message and nothing else after the turn."""
    a, sess = agent_with_history
    events = await _collect_events(db_session, a, sess, persist=False)

    # Event stream still flows normally so the visitor sees a reply.
    types = [e["type"] for e in events]
    assert "meta" in types
    assert "done" in types

    # No new messages written — the user turn and assistant reply both
    # stayed out of the DB.
    assert await _count_messages(db_session, sess.id) == 1


async def test_persist_true_writes_both_messages(db_session, agent_with_history, stubbed_jlmlh):
    """Regression: the default (persist=True) keeps the historical
    write behavior so the embed flow is unaffected."""
    a, sess = agent_with_history
    await _collect_events(db_session, a, sess, persist=True)

    # 1 seeded prior + 1 user + 1 assistant = 3
    assert await _count_messages(db_session, sess.id) == 3


async def test_persist_false_does_not_load_history(db_session, agent_with_history, stubbed_jlmlh):
    """The LLM must see only the current user message — the seeded
    'earlier turn' prior must NOT appear in the history list passed
    to the chat jlmlh."""
    a, sess = agent_with_history
    await _collect_events(db_session, a, sess, persist=False)

    assert len(stubbed_jlmlh["history"]) == 1
    history = stubbed_jlmlh["history"][-1]
    # No prior history was loaded into context.
    assert history == []
    # The current user turn is always passed through (as the
    # jlmlh appends it itself in run_chat_turn).
    assert stubbed_jlmlh["user_content"][-1] == "new turn"


async def test_persist_true_loads_history(db_session, agent_with_history, stubbed_jlmlh):
    """Companion to the previous test: persist=True DOES include the
    prior turn in the LLM context, proving the gate is what's keeping
    it out under persist=False (and not, say, a stray filter)."""
    a, sess = agent_with_history
    await _collect_events(db_session, a, sess, persist=True)

    history = stubbed_jlmlh["history"][-1]
    # Prior turn is in the history list (as a BaseMessage).
    assert len(history) == 1
    assert getattr(history[0], "content", None) == "earlier turn"


async def test_persist_default_is_true(db_session, agent_with_history, stubbed_jlmlh):
    """No ``persist=`` argument should default to ``True`` — embed
    flow callers don't pass the flag and must keep persisting."""
    a, sess = agent_with_history
    await _collect_events(db_session, a, sess)

    assert await _count_messages(db_session, sess.id) == 3
