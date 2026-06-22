"""Integration tests for /admin/chat-log/* (P0-2).

Exercises the list + detail endpoints against a real FastAPI app +
AsyncSession stack via the shared ``client`` fixture. Seeds one row
in each of the 3 sources (login / public_share / widget_embed), then
verifies list filtering, pagination, and detail shapes.
"""
from __future__ import annotations

import uuid as _uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.agent_template import AgentTemplate
from app.models.conversation import Conversation
from app.models.message import Message, Role
from app.models.user import User
from app.models.widget_agent import WidgetAgent
from app.models.widget_message import WidgetMessage
from app.models.widget_session import WidgetSession
from app.models.widget_token import WidgetToken


# --------------------------------------------------------------------
# fixtures (local — not in conftest because no other test file needs them)
# --------------------------------------------------------------------


@pytest_asyncio.fixture(autouse=True)
async def _clean_chat_log_tables():
    """Truncate chat-log tables before EVERY test in this file.

    The shared ``app_test`` DB persists across pytest invocations.
    Each test re-inserts through ``seeded`` / ``admin_client``, so we
    need a clean slate before each one — otherwise counts drift
    (``test_list_returns_all_three_sources`` expects total=3 but
    gets 6 because two prior tests already inserted).

    Uses its own short-lived connection (not the function-scoped
    ``test_engine``) so the TRUNCATE commits independently of the
    per-test db_session transaction. The next ``db_session``
    instance starts a fresh transaction and sees the empty tables."""
    import os
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    url = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+asyncpg://app:app@db:5432/app_test",
    )
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(
                "TRUNCATE TABLE messages, conversations, widget_messages, "
                "widget_sessions, widget_tokens, widget_agents, "
                "agent_templates, users, rate_limit_config "
                "RESTART IDENTITY CASCADE"
            ))
        yield
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def admin_client(client, db_session):
    """HTTP client whose registered user has is_admin=True.

    Mirrors the helper in test_admin_rate_limit.py. Kept local to
    this file because no other test file currently needs it; promote
    to conftest.py when a second consumer appears."""
    email = f"admin+{_uuid.uuid4().hex[:8]}@example.com"
    r = await client.post("/api/v1/auth/register", json={
        "email": email, "password": "password123",
    })
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    user = (await db_session.scalars(
        select(User).order_by(User.created_at.desc()).limit(1)
    )).first()
    assert user is not None and user.email == email
    user.is_admin = True
    await db_session.commit()
    return client, {"Authorization": f"Bearer {token}"}, user


@pytest_asyncio.fixture
async def seeded(db_session):
    """One conversation/session per source, each with 2 messages.

    Returns a dict of refs so individual tests can reach into the
    specific rows they care about (e.g. to assert the detail
    endpoint returns the right message thread)."""
    user = User(
        email=f"u+{_uuid.uuid4().hex[:8]}@example.com",
        display_name="Alice",
        password_hash="x",
        is_admin=False,
    )
    db_session.add(user)
    await db_session.flush()

    tpl = AgentTemplate(
        name=f"tpl-{_uuid.uuid4().hex[:6]}",
        system_prompt="you are helpful",
        model="gpt-4o-mini",
        enabled=True,
    )
    db_session.add(tpl)
    await db_session.flush()

    # ---- login source ----
    conv = Conversation(
        user_id=user.id, title="退款流程",
        model="gpt-4o-mini", agent_template_id=tpl.id,
    )
    db_session.add(conv)
    await db_session.flush()
    db_session.add_all([
        Message(conversation_id=conv.id, role=Role.user,
                content="请问怎么申请退款？"),
        Message(conversation_id=conv.id, role=Role.assistant,
                content="请提供订单号，我来帮您查。"),
    ])

    # ---- public_share source ----
    agent = WidgetAgent(
        name=f"agent-{_uuid.uuid4().hex[:6]}",
        description="客户支持",
        system_prompt="you are support",
        model="gpt-4o-mini",
        enabled=True,
        is_public=True,
        share_slug=f"share-{_uuid.uuid4().hex[:6]}",
    )
    db_session.add(agent)
    await db_session.flush()

    share_sess = WidgetSession(
        widget_agent_id=agent.id,
        visitor_id="visitor-aaaa-bbbb",
        title="在线客服咨询",
        is_default=True,
    )
    db_session.add(share_sess)
    await db_session.flush()
    db_session.add_all([
        WidgetMessage(widget_session_id=share_sess.id, role="user",
                      content="你好，营业时间？"),
        WidgetMessage(widget_session_id=share_sess.id, role="assistant",
                      content="9:00-18:00 欢迎光临"),
    ])

    # ---- widget_embed source ----
    # ``token_plain`` has a UNIQUE constraint, so use a per-run UUID
    # suffix. Plaintext format doesn't matter — the seeded row is
    # only used to attach a session and verify the list/detail
    # endpoints.
    token = WidgetToken(
        name=f"token-{_uuid.uuid4().hex[:6]}",
        token_plain=f"plain-{_uuid.uuid4().hex}",
        widget_agent_id=agent.id,
        enabled=True,
    )
    db_session.add(token)
    await db_session.flush()

    embed_sess = WidgetSession(
        widget_token_id=token.id,
        visitor_id="visitor-cccc-dddd",
        title="嵌入式访客",
        is_default=True,
    )
    db_session.add(embed_sess)
    await db_session.flush()
    db_session.add_all([
        WidgetMessage(widget_session_id=embed_sess.id, role="user",
                      content="嵌入式 widget 的第一条"),
        WidgetMessage(widget_session_id=embed_sess.id, role="assistant",
                      content="嵌入式 widget 的回复"),
    ])

    await db_session.commit()

    return {
        "user": user,
        "tpl": tpl,
        "conv": conv,
        "agent": agent,
        "token": token,
        "share_sess": share_sess,
        "embed_sess": embed_sess,
    }


# --------------------------------------------------------------------
# auth gate
# --------------------------------------------------------------------


async def test_list_requires_admin(client, seeded):
    """Non-admin token → 403."""
    email = f"u+{_uuid.uuid4().hex[:8]}@example.com"
    r = await client.post("/api/v1/auth/register", json={
        "email": email, "password": "password123",
    })
    assert r.status_code == 201
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r2 = await client.get("/api/v1/admin/chat-log/conversations", headers=headers)
    assert r2.status_code == 403


async def test_list_requires_auth(client):
    r = await client.get("/api/v1/admin/chat-log/conversations")
    assert r.status_code == 401


# --------------------------------------------------------------------
# list — happy paths
# --------------------------------------------------------------------


async def test_list_returns_all_three_sources(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get("/api/v1/admin/chat-log/conversations", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert len(body["items"]) == 3

    sources = {item["source"] for item in body["items"]}
    assert sources == {"login", "public_share", "widget_embed"}


async def test_list_filter_by_source(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"source": "public_share"}, headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1
    assert len(body["items"]) == 1
    assert body["items"][0]["source"] == "public_share"


async def test_list_keyword_matches_title(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"q": "退款"}, headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # "退款流程" matches the login conversation title.
    assert body["total"] == 1
    assert body["items"][0]["source"] == "login"


async def test_list_keyword_matches_first_user_message(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"q": "营业时间"}, headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["source"] == "public_share"


async def test_list_keyword_no_match_returns_empty(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"q": "不存在的中文关键词xyz"}, headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 0
    assert body["items"] == []


async def test_list_filter_by_user_email(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"user_email": seeded["user"].email}, headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["source"] == "login"


async def test_list_filter_by_visitor_id(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"visitor_id": "visitor-cccc"}, headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["source"] == "widget_embed"


async def test_list_pagination(admin_client, seeded):
    client, headers, _ = admin_client
    # limit=1 + offset=0 → first row only
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"limit": 1, "offset": 0}, headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    assert len(body["items"]) == 1
    first_id = body["items"][0]["id"]

    # offset=1 → next row
    r2 = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"limit": 1, "offset": 1}, headers=headers,
    )
    body2 = r2.json()
    assert body2["items"][0]["id"] != first_id


async def test_list_limit_hard_cap_rejected(admin_client, seeded):
    """limit > 200 → 422 (Pydantic ge/le enforcement)."""
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"limit": 500}, headers=headers,
    )
    assert r.status_code == 422


async def test_list_includes_message_preview_and_count(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations",
        params={"source": "login"}, headers=headers,
    )
    body = r.json()
    item = body["items"][0]
    assert item["message_count"] == 2
    assert item["last_message_preview"]
    # First user message is "请问怎么申请退款？" — the *last* (assistant)
    # is the preview.
    assert "订单号" in item["last_message_preview"]


# --------------------------------------------------------------------
# detail
# --------------------------------------------------------------------


async def test_detail_login(admin_client, seeded):
    client, headers, _ = admin_client
    conv = seeded["conv"]
    r = await client.get(
        f"/api/v1/admin/chat-log/conversations/login/{conv.id}",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "login"
    assert body["title"] == "退款流程"
    assert body["actor_label"].startswith("Alice <")
    assert body["agent_name"] == seeded["tpl"].name
    assert len(body["messages"]) == 2
    assert body["messages"][0]["role"] == "user"
    assert "退款" in body["messages"][0]["content"]


async def test_detail_public_share(admin_client, seeded):
    client, headers, _ = admin_client
    sess = seeded["share_sess"]
    r = await client.get(
        f"/api/v1/admin/chat-log/conversations/public_share/{sess.id}",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "public_share"
    assert body["title"] == "在线客服咨询"
    assert body["agent_name"] == seeded["agent"].name
    assert len(body["messages"]) == 2


async def test_detail_widget_embed(admin_client, seeded):
    client, headers, _ = admin_client
    sess = seeded["embed_sess"]
    r = await client.get(
        f"/api/v1/admin/chat-log/conversations/widget_embed/{sess.id}",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "widget_embed"
    assert body["agent_name"] == seeded["agent"].name


async def test_detail_wrong_source_404(admin_client, seeded):
    """Asking for a login conversation under widget_embed → 404.

    This is the safety net that prevents a UUID from one table
    silently resolving in another."""
    client, headers, _ = admin_client
    conv = seeded["conv"]
    r = await client.get(
        f"/api/v1/admin/chat-log/conversations/widget_embed/{conv.id}",
        headers=headers,
    )
    assert r.status_code == 404


async def test_detail_unknown_id_404(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        f"/api/v1/admin/chat-log/conversations/login/{_uuid.uuid4()}",
        headers=headers,
    )
    assert r.status_code == 404


async def test_detail_bad_uuid_400(admin_client, seeded):
    client, headers, _ = admin_client
    r = await client.get(
        "/api/v1/admin/chat-log/conversations/login/not-a-uuid",
        headers=headers,
    )
    assert r.status_code == 400


async def test_detail_invalid_source_422(admin_client, seeded):
    """Source enum rejected by FastAPI → 422, not a confusing 404."""
    client, headers, _ = admin_client
    r = await client.get(
        f"/api/v1/admin/chat-log/conversations/not_a_source/{_uuid.uuid4()}",
        headers=headers,
    )
    assert r.status_code == 422
