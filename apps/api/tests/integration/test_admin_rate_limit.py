# tests/integration/test_admin_rate_limit.py
"""Integration tests for the admin rate-limit config endpoints
(``GET /api/v1/admin/rate-limit-config`` and the ``PUT`` form).

The service layer (cache invalidation, partial-PATCH semantics) is
exercised by the service-level tests below. The HTTP tests verify
the wire contract: 403 for non-admins, the ``source`` field, and
that ``updated_by`` round-trips.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core import rate_limit
from app.core import redis as _redis_module
from app.models.rate_limit_config import RateLimitConfig
from app.models.user import User
from app.services.rate_limit_config_service import (
    RateLimitConfigService, RateLimitSnapshot, get_active_config,
)


# ---------- autouse fixtures --------------------------------------------

@pytest_asyncio.fixture(autouse=True)
async def _reset_rate_limit_config(db_session):
    """Reset the rate_limit_config row to migration-seeded defaults
    before every test in this module. The conftest doesn't truncate
    between tests, so leftover edits from a previous test would
    poison the next one (e.g. test N sets per_user=7, test N+1
    expects 60)."""
    from datetime import datetime, timezone
    row = await db_session.get(RateLimitConfig, 1)
    if row is None:
        # First test in the run — the conftest's `create_all` already
        # created the table, but the migration's seed row was never
        # inserted (we use Base.metadata.create_all, not alembic).
        # Add it with the same defaults the migration would have.
        row = RateLimitConfig(
            id=1, enabled=True,
            per_user_per_hour=60, per_visitor_per_hour=60,
            per_widget_token_per_hour=600, per_ip_per_hour=120,
            updated_by=None,
            updated_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
        )
        db_session.add(row)
    else:
        row.enabled = True
        row.per_user_per_hour = 60
        row.per_visitor_per_hour = 60
        row.per_widget_token_per_hour = 600
        row.per_ip_per_hour = 120
        row.updated_by = None
    await db_session.commit()
    # Also clear the Redis cache so a previous test's snapshot doesn't
    # leak via the cached value.
    try:
        await _redis_module.redis_client.delete("rl:cfg")
    except Exception:
        # Redis may be unavailable; the limiter's fail-open path
        # handles that case.
        pass
    yield


# ---------- HTTP-layer integration ----------------------------------------


async def test_get_rate_limit_config_requires_admin(client):
    import uuid as _uuid
    email = f"alice+{_uuid.uuid4().hex[:8]}@example.com"
    r = await client.post("/api/v1/auth/register", json={
        "email": email, "password": "password123",
    })
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    r2 = await client.get("/api/v1/admin/rate-limit-config", headers=headers)
    assert r2.status_code == 403


@pytest_asyncio.fixture
async def admin_client(client, db_session):
    """An HTTP client whose registered user has is_admin=True.

    Uses a unique email per call so test order / repeated runs don't
    trigger 409s on the register step. The fresh user is the most
    recent one in the DB, so the admin flag flip is unambiguous."""
    import uuid as _uuid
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


async def test_get_returns_seeded_row(admin_client):
    """A freshly-migrated DB has the singleton row seeded by the
    migration — the GET endpoint must return it, with source='db'."""
    client, headers, _ = admin_client
    r = await client.get("/api/v1/admin/rate-limit-config", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True
    assert body["per_user_per_hour"] == 60
    assert body["per_visitor_per_hour"] == 60
    assert body["per_widget_token_per_hour"] == 600
    assert body["per_ip_per_hour"] == 120
    assert body["source"] == "db"
    assert body["updated_by"] is None  # migration didn't set one


async def test_put_partial_update_only_touches_sent_fields(admin_client, db_session):
    """Operator sends only per_user_per_hour → other fields stay put."""
    client, headers, _ = admin_client

    r = await client.put(
        "/api/v1/admin/rate-limit-config", headers=headers,
        json={"per_user_per_hour": 30},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["per_user_per_hour"] == 30
    # Unchanged fields stay at the migration defaults.
    assert body["per_visitor_per_hour"] == 60
    assert body["per_widget_token_per_hour"] == 600
    assert body["per_ip_per_hour"] == 120
    assert body["enabled"] is True
    assert body["source"] == "db"

    # And the row in the DB reflects the same. The autouse fixture
    # already loaded the row, so we `refresh` (not `expire_all` —
    # that triggers lazy loads outside the greenlet) to pick up the
    # route's commit.
    row = await db_session.get(RateLimitConfig, 1)
    await db_session.refresh(row)
    assert row.per_user_per_hour == 30
    assert row.per_visitor_per_hour == 60


async def test_put_records_updated_by(admin_client, db_session):
    """The PUT body doesn't carry `updated_by`; the route fills it
    from the current user. Verify that round-trip."""
    client, headers, user = admin_client

    r = await client.put(
        "/api/v1/admin/rate-limit-config", headers=headers,
        json={"enabled": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is False
    assert body["updated_by"] == str(user.id)

    # And the row actually has it.
    row = await db_session.get(RateLimitConfig, 1)
    await db_session.refresh(row)
    assert row.enabled is False
    assert str(row.updated_by) == str(user.id)


async def test_put_rejects_zero(admin_client):
    """Pydantic `ge=1` blocks values < 1. The service never sees them."""
    client, headers, _ = admin_client
    r = await client.put(
        "/api/v1/admin/rate-limit-config", headers=headers,
        json={"per_user_per_hour": 0},
    )
    assert r.status_code == 422


async def test_put_empty_body_is_noop(admin_client, db_session):
    """Empty body → no field changes, updated_at still gets bumped so
    the audit trail reflects the click. (We don't strictly require
    updated_at to change here — just that nothing breaks.)"""
    client, headers, _ = admin_client
    r = await client.put(
        "/api/v1/admin/rate-limit-config", headers=headers, json={},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Migration-seeded defaults still in place.
    assert body["per_user_per_hour"] == 60


# ---------- service-layer (cache + service update) -----------------------


async def test_get_active_config_falls_through_to_db_then_caches(db_session):
    """The `get()` path: cache miss → DB read → cache populate. Uses
    real Redis (the test container has access to the `redis:6379`
    service). The autouse fixture clears `rl:cfg` between tests so
    we start cold."""
    from app.services.rate_limit_config_service import RateLimitConfigService

    svc = RateLimitConfigService(db_session)

    snap1 = await svc.get()
    assert snap1.per_user_per_hour == 60  # seeded by reset fixture

    # Mutate the row directly. The cache should still hold the stale value.
    row = await db_session.get(RateLimitConfig, 1)
    row.per_user_per_hour = 99
    await db_session.commit()

    snap_cached = await svc.get()
    assert snap_cached.per_user_per_hour == 60  # cache hit, stale

    # Drop the cache → next get() re-reads from DB.
    await _redis_module.redis_client.delete("rl:cfg")
    snap_fresh = await svc.get()
    assert snap_fresh.per_user_per_hour == 99


async def test_update_invalidates_cache_immediately(db_session):
    """`update()` must `DEL` the cache key so the next `get()` sees
    the new value — this is the "live edit" contract."""
    from app.services.rate_limit_config_service import RateLimitConfigService
    from app.schemas.admin import RateLimitConfigUpdate

    svc = RateLimitConfigService(db_session)

    # Warm the cache.
    await svc.get()

    # Mutate via the service — should DEL the cache.
    new_snap = await svc.update(
        RateLimitConfigUpdate(per_user_per_hour=42),
        updated_by=None,
    )
    assert new_snap.per_user_per_hour == 42

    # Next get() must re-read from DB, not from the (now-stale, but
    # DELed) cache. So it should see 42.
    snap_after = await svc.get()
    assert snap_after.per_user_per_hour == 42


async def test_get_falls_back_to_env_when_row_missing(db_session):
    """If the operator drops the singleton row, `get()` returns the
    env defaults — never crashes."""
    from app.services.rate_limit_config_service import RateLimitConfigService

    svc = RateLimitConfigService(db_session)

    # Wipe the row.
    row = await db_session.get(RateLimitConfig, 1)
    await db_session.delete(row)
    await db_session.commit()
    await _redis_module.redis_client.delete("rl:cfg")

    snap = await svc.get()
    # Env defaults — whatever the test environment says.
    from app.core.config import settings
    assert snap.per_user_per_hour == settings.rate_limit_chat_per_user_per_hour


async def test_limiter_reads_db_value_after_cache_invalidation(
    db_session, monkeypatch,
):
    """End-to-end: admin PUTs a new limit, the next inbound chat
    request's limiter reads the new value via get_active_config()."""
    from app.services.rate_limit_config_service import RateLimitConfigService
    from app.schemas.admin import RateLimitConfigUpdate

    # Point the module-level `get_active_config` import at a test-scoped
    # version that uses `db_session`. The limiter's `_resolve_times`
    # imports this at call time, so a monkeypatch here is enough.
    async def test_get_active_config():
        return await RateLimitConfigService(db_session).get()
    monkeypatch.setattr(rate_limit, "get_active_config", test_get_active_config)

    # Admin sets per_user to 7.
    svc = RateLimitConfigService(db_session)
    await svc.update(
        RateLimitConfigUpdate(per_user_per_hour=7),
        updated_by=None,
    )

    # The limiter resolves times from the service — should be 7.
    times = await rate_limit.chat_user_limit._resolve_times()
    assert times == 7

    # Flip the env kill-switch — the limiter should return 0 (disabled).
    monkeypatch.setattr(rate_limit.settings, "rate_limit_enabled", False)
    try:
        times2 = await rate_limit.chat_user_limit._resolve_times()
        assert times2 == 0
    finally:
        monkeypatch.setattr(rate_limit.settings, "rate_limit_enabled", True)

    # And re-enable + flip DB `enabled` → still 0.
    await svc.update(
        RateLimitConfigUpdate(enabled=False, per_user_per_hour=7),
        updated_by=None,
    )
    times3 = await rate_limit.chat_user_limit._resolve_times()
    assert times3 == 0
