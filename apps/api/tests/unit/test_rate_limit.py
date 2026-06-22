"""Unit tests for the P0-1 rate limiter (app.core.rate_limit).

These tests use fakeredis (in-memory Redis) to exercise the limiter
without a live Redis instance. They DO NOT touch the DB — the limiter
is a pure Redis-backed dependency, and DB-backed config (admin-editable
limits) is tested in tests/integration/.

Each test that exercises ``__call__`` swaps the limiter's ``.redis``
attribute for a fresh ``FakeRedis()`` so bucket counts don't leak
between tests.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from fakeredis import aioredis as fakeredis_aioredis

from app.core import rate_limit
from app.core.rate_limit import (
    ChatRateLimit,
    get_ip,
    ip_key,
    user_key,
    visitor_key,
    widget_token_key,
)


# ---------- key extraction (pure functions, no Redis) -----------------------


def _mock_request(path: str = "/", headers: dict[str, str] | None = None,
                  client_host: str = "1.2.3.4"):
    """Build a minimal stand-in for ``fastapi.Request`` that satisfies
    only what the key extractors touch (.url.path, .headers, .client)."""

    class _URL:
        def __init__(self, p):
            self.path = p

    class _Client:
        def __init__(self, h):
            self.host = h

    class _Req:
        def __init__(self):
            self.url = _URL(path)
            self.headers = headers or {}
            self.client = _Client(client_host)

    return _Req()


def test_user_key_extracts_token_hash():
    req = _mock_request(
        path="/api/v1/conversations/abc/messages",
        headers={"Authorization": "Bearer some-jwt-token-value"},
    )
    key = user_key(req)
    # Must be a deterministic 16-char hex hash prefixed by the bucket
    # kind. We don't pin the exact hash (it's sha256 — pinned in
    # _hash_token) but we pin the prefix and length.
    assert key.startswith("user:")
    assert len(key.split(":", 1)[1]) == 16
    assert all(c in "0123456789abcdef" for c in key.split(":", 1)[1])


def test_user_key_falls_back_to_ip_when_no_auth():
    req = _mock_request(
        path="/api/v1/conversations/abc/messages",
        headers={},
        client_host="9.8.7.6",
    )
    assert user_key(req) == "ip:9.8.7.6"


def test_visitor_key_extracts_header():
    req = _mock_request(
        path="/api/v1/public/chat/slug/sessions/sid/messages",
        headers={"X-Visitor-Id": "visitor-uuid-1234"},
    )
    assert visitor_key(req) == "visitor:visitor-uuid-1234"


def test_visitor_key_falls_back_to_ip_without_header():
    req = _mock_request(
        path="/api/v1/public/chat/slug/sessions/sid/messages",
        headers={},
        client_host="5.6.7.8",
    )
    assert visitor_key(req) == "ip:5.6.7.8"


def test_widget_token_key_extracts_path():
    req = _mock_request(
        path="/api/v1/widget/tk_abc123/sessions/sid/messages",
        headers={},
    )
    assert widget_token_key(req) == "widget:tk_abc123"


def test_widget_token_key_falls_back_to_ip_on_bad_path():
    """If the URL doesn't match the expected shape, fall back to IP
    rather than 500'ing the endpoint."""
    req = _mock_request(path="/something/else", headers={}, client_host="1.1.1.1")
    assert widget_token_key(req) == "ip:1.1.1.1"


def test_ip_key_uses_xff_when_present():
    req = _mock_request(
        path="/x", headers={"X-Forwarded-For": "10.0.0.1, 192.168.1.1"},
    )
    # We trust the first hop only — single nginx in front of us.
    assert get_ip(req) == "10.0.0.1"
    assert ip_key(req) == "ip:10.0.0.1"


def test_ip_key_falls_back_to_client_host():
    req = _mock_request(path="/x", headers={}, client_host="203.0.113.5")
    assert ip_key(req) == "ip:203.0.113.5"


# ---------- ChatRateLimit.__call__ behavior --------------------------------


@pytest.fixture
def fake_redis():
    """Fresh in-memory Redis per test."""
    return fakeredis_aioredis.FakeRedis(decode_responses=True)


@pytest.fixture(autouse=True)
def restore_limiter_redis():
    """Snapshot the module-level limiters' .redis before each test and
    restore after, so per-test patches don't leak."""
    saved = {
        name: lim.redis
        for name, lim in [
            ("chat_user_limit", rate_limit.chat_user_limit),
            ("chat_visitor_limit", rate_limit.chat_visitor_limit),
            ("chat_widget_limit", rate_limit.chat_widget_limit),
            ("chat_ip_limit", rate_limit.chat_ip_limit),
        ]
    }
    yield
    for name, lim in [
        ("chat_user_limit", rate_limit.chat_user_limit),
        ("chat_visitor_limit", rate_limit.chat_visitor_limit),
        ("chat_widget_limit", rate_limit.chat_widget_limit),
        ("chat_ip_limit", rate_limit.chat_ip_limit),
    ]:
        lim.redis = saved[name]


async def test_rate_limit_increments_and_blocks(fake_redis):
    """First N requests pass, (N+1)th raises 429."""
    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=user_key,
        env_default=3, times=3,
    )
    limiter.redis = fake_redis
    req = _mock_request(
        path="/api/v1/conversations/abc/messages",
        headers={"Authorization": "Bearer token-x"},
    )
    # First 3 pass.
    for _ in range(3):
        await limiter(req)
    # 4th is blocked.
    with pytest.raises(HTTPException) as exc_info:
        await limiter(req)
    assert exc_info.value.status_code == 429
    assert exc_info.value.headers["Retry-After"] == "3600"
    assert "rate limit exceeded: 3 per 3600s" in exc_info.value.detail


async def test_rate_limit_different_keys_have_independent_buckets(fake_redis):
    """Two visitors with different tokens each get their own bucket."""
    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=user_key,
        env_default=2, times=2,
    )
    limiter.redis = fake_redis
    req_a = _mock_request(
        path="/x", headers={"Authorization": "Bearer token-a"},
    )
    req_b = _mock_request(
        path="/x", headers={"Authorization": "Bearer token-b"},
    )
    await limiter(req_a)
    await limiter(req_a)
    with pytest.raises(HTTPException):
        await limiter(req_a)
    # token-b is untouched — should still pass.
    await limiter(req_b)
    await limiter(req_b)
    with pytest.raises(HTTPException):
        await limiter(req_b)


async def test_rate_limit_fails_open_on_redis_error(fake_redis, monkeypatch):
    """If Redis raises, the limiter logs and lets the request through —
    blocking chat because the limiter is down would be strictly worse
    than letting traffic through unmetered."""
    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=user_key,
        env_default=1, times=1,
    )
    limiter.redis = fake_redis

    async def boom(*_args, **_kwargs):
        from redis.exceptions import ConnectionError as RedisConnectionError
        raise RedisConnectionError("redis is down")

    monkeypatch.setattr(limiter.redis, "incr", boom)
    req = _mock_request(path="/x", headers={"Authorization": "Bearer x"})
    # First call: incr raises, fail-open kicks in, no HTTPException.
    await limiter(req)
    # Second call: same path, still no exception.
    await limiter(req)


async def test_rate_limit_disabled_short_circuits(fake_redis, monkeypatch):
    """When the master switch is off, the limiter doesn't touch Redis
    at all (no incr, no expire)."""
    # No `times` override — let the env kill-switch decide.
    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=user_key,
        env_default=1,
    )
    limiter.redis = fake_redis

    incr_called = False

    async def tracking_incr(*_args, **_kwargs):
        nonlocal incr_called
        incr_called = True
        return 1

    monkeypatch.setattr(limiter.redis, "incr", tracking_incr)
    monkeypatch.setattr(rate_limit.settings, "rate_limit_enabled", False)
    try:
        req = _mock_request(path="/x", headers={"Authorization": "Bearer x"})
        # Hammer it — never blocks, never even reads Redis.
        for _ in range(10):
            await limiter(req)
        assert incr_called is False
    finally:
        monkeypatch.setattr(rate_limit.settings, "rate_limit_enabled", True)


async def test_rate_limit_key_func_exception_falls_back_to_ip(fake_redis):
    """If the key_func itself raises (e.g. weird header shape), the
    limiter must NOT 500 the endpoint — it falls back to the IP bucket."""
    def broken_key(_request):
        raise RuntimeError("key extraction blew up")

    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=broken_key,
        env_default=2, times=2,
    )
    limiter.redis = fake_redis
    req = _mock_request(path="/x", headers={}, client_host="7.7.7.7")
    # First two use the IP fallback bucket.
    await limiter(req)
    await limiter(req)
    # Third trips the IP bucket — proves we fell back to IP, not the
    # broken key.
    with pytest.raises(HTTPException):
        await limiter(req)


async def test_resolve_times_uses_times_override(fake_redis, monkeypatch):
    """The ``times`` instance attribute short-circuits the config
    service read entirely — used by tests that don't stand up a DB."""
    from app.services.rate_limit_config_service import get_active_config

    async def boom(*_args, **_kwargs):
        raise RuntimeError("get_active_config should not be called")

    monkeypatch.setattr(rate_limit, "get_active_config", boom)
    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=user_key,
        env_default=999, times=5,
    )
    assert await limiter._resolve_times() == 5
    # Setting times=None forces the config-service path; with boom
    # patched in, it must fall through to env_default.
    limiter.times = None
    assert await limiter._resolve_times() == 999


async def test_resolve_times_zero_means_disabled(fake_redis, monkeypatch):
    """``times=0`` short-circuits to 0 (disabled) even if the config
    service would have returned a positive cap."""
    limiter = ChatRateLimit(
        kind="user", window_seconds=3600, key_func=user_key,
        env_default=10, times=0,
    )
    assert await limiter._resolve_times() == 0