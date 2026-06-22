# tests/integration/test_chat_flow.py
import pytest
import pytest_asyncio
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from app.main import app


async def _register_and_login(client, email: str | None = None):
    import uuid as _uuid
    if email is None:
        email = f"alice+{_uuid.uuid4().hex[:8]}@example.com"
    r = await client.post("/api/v1/auth/register", json={
        "email": email, "password": "password123",
    })
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


async def test_full_chat_flow(client, monkeypatch):
    # Mock the LLM at the chat_service layer by patching _pick_llm so
    # we don't need an LlmSource row seeded in the DB. _pick_llm is the
    # one place every chat path goes through for model selection.
    from unittest.mock import AsyncMock
    fake = FakeMessagesListChatModel(responses=[AIMessage(content="Hi from fake LLM")])
    monkeypatch.setattr(
        "app.services.chat_service._pick_llm",
        AsyncMock(return_value=(fake, "fake-model")),
    )

    token = await _register_and_login(client)

    headers = {"Authorization": f"Bearer {token}"}

    # create conversation
    r = await client.post("/api/v1/conversations", json={"title": "First"}, headers=headers)
    assert r.status_code == 201, r.text
    conv_id = r.json()["id"]

    # list conversations
    r2 = await client.get("/api/v1/conversations", headers=headers)
    assert r2.status_code == 200
    assert len(r2.json()) == 1

    # send message (SSE) — parse the stream
    r3 = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "hello"},
        headers=headers,
    )
    assert r3.status_code == 200
    body = r3.text
    assert "event: meta" in body
    assert "event: delta" in body
    assert "Hi from fake LLM" in body
    assert "event: done" in body

    # list messages
    r4 = await client.get(f"/api/v1/conversations/{conv_id}/messages", headers=headers)
    assert r4.status_code == 200
    msgs = r4.json()
    assert len(msgs) == 2  # user + assistant
    assert msgs[0]["role"] == "user"
    assert msgs[0]["content"] == "hello"
    assert msgs[1]["role"] == "assistant"
    assert "Hi from fake LLM" in msgs[1]["content"]


async def test_chat_rate_limit_returns_429(client, monkeypatch):
    """P0-1: the (N+1)th POST in a window returns 429 with Retry-After.

    Patches the user limiter down to 2 hits so the test runs fast.
    Goes through the real FastAPI Depends chain against real Redis
    (the api-tests container reaches ``redis:6379`` via the
    ``jlmlh-agent_default`` network), exercising the wiring in
    ``messages.send_message``.
    """
    from app.core import rate_limit
    from app.core import redis as _redis_module

    # Wipe any pre-existing bucket for this test's identity so leftover
    # state from a previous run doesn't poison the count.
    await _redis_module.redis_client.delete("rl:cfg")
    rate_limit.chat_user_limit.times = 2
    try:
        # Mock the LLM (otherwise the SSE stream blocks waiting for
        # real generation). Same pattern as the chat-flow test above:
        # patch _pick_llm at the chat_service module level.
        from unittest.mock import AsyncMock
        from langchain_core.language_models.fake_chat_models import (
            FakeMessagesListChatModel,
        )
        from langchain_core.messages import AIMessage
        fake_llm = FakeMessagesListChatModel(responses=[AIMessage(content="ok")])
        monkeypatch.setattr(
            "app.services.chat_service._pick_llm",
            AsyncMock(return_value=(fake_llm, "fake-model")),
        )

        token = await _register_and_login(client)
        headers = {"Authorization": f"Bearer {token}"}
        # Wipe the per-user bucket for THIS test's token so a previous
        # run's count doesn't bleed in. Hashing the token mirrors the
        # user_key path inside the limiter.
        import hashlib
        bucket_user = (
            f"rl:chat:user:{hashlib.sha256(token.encode()).hexdigest()[:16]}"
        )
        # The bucket key in the limiter also includes the time-window
        # suffix; nuke any matching keys via SCAN so we don't depend
        # on the current window index.
        async for k in _redis_module.redis_client.scan_iter(
            match=f"{bucket_user}:*", count=100,
        ):
            await _redis_module.redis_client.delete(k)
        async for k in _redis_module.redis_client.scan_iter(
            match="rl:chat:ip:*", count=100,
        ):
            await _redis_module.redis_client.delete(k)

        r = await client.post("/api/v1/conversations", json={"title": "rl"}, headers=headers)
        assert r.status_code == 201, r.text
        conv_id = r.json()["id"]

        # First two POSTs are within the limit — both should return 200
        # (or at least not 429). SSE bodies are streamy, so we just
        # check status_code here; the streaming correctness is already
        # covered by test_full_chat_flow above.
        for _ in range(2):
            r_ok = await client.post(
                f"/api/v1/conversations/{conv_id}/messages",
                json={"content": "hi"}, headers=headers,
            )
            assert r_ok.status_code == 200, r_ok.text

        # Third POST trips the rate limit.
        r_blocked = await client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            json={"content": "hi"}, headers=headers,
        )
        assert r_blocked.status_code == 429
        assert r_blocked.headers.get("Retry-After") == "3600"
        body = r_blocked.json()
        assert "rate limit exceeded" in body["detail"]
    finally:
        # Restore so other tests (and follow-ups in this run) aren't
        # affected by the patched-down limit. ``times=None`` switches
        # the limiter back to "read from config service on each call".
        rate_limit.chat_user_limit.times = None
