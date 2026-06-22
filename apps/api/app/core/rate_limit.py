"""Per-request rate limiter for the high-cost LLM endpoints.

Three LLM endpoints (chat / public share / widget embed) share one
limiter pattern: a tight **per-identity** bucket (user / visitor /
widget_token) plus a looser **per-IP** safety net. Both buckets are
checked on every request, so a logged-in user can't bypass by rotating
visitor ids, and an anonymous flooder can't bypass by rotating tokens.

**Limit source.** The per-hour cap is resolved on every request via
:func:`get_active_config` (Redis-cached DB row → env defaults on
cache/DB failure). Admin edits the row in the admin UI → service
invalidates the Redis cache → next inbound request re-reads and
enforces the new value. This is what "live edit" buys us.

Tests can override the cap on a per-instance basis by setting
``limiter.times = N`` (or passing ``times=N`` to the constructor) —
that value is returned by ``_resolve_times`` instead of consulting the
config service. Used by the integration test that exercises the
``429`` path with a tight limit.

The implementation reuses the existing ``redis.asyncio`` client — no new
dependency. The limiter **fails open** on Redis errors: blocking chat
because the limiter is down is worse than letting traffic through
unmetered.

Wiring (see ``app.api.v1.{messages,public,widget}``):

.. code-block:: python

    @router.post(...)
    async def send_message(
        ...,
        _rl_user=Depends(chat_user_limit),
        _rl_ip=Depends(chat_ip_limit),
    ): ...
"""
from __future__ import annotations

import hashlib
import logging
import time
from typing import Awaitable, Callable

from fastapi import HTTPException, Request, status
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.redis import redis_client
from app.services.rate_limit_config_service import get_active_config

log = logging.getLogger(__name__)


def get_ip(request: Request) -> str:
    """Return the best-guess client IP.

    Trust ``X-Forwarded-For`` because we sit behind a single nginx hop
    (see ``docker/nginx/nginx.conf`` which sets ``X-Forwarded-For`` from
    ``$proxy_add_x_forwarded_for``). Multi-hop XFF would need a
    trusted-proxy allowlist — out of scope for this single-hop topology.
    """
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _hash_token(token: str) -> str:
    """Stable per-bearer-token bucket key.

    SHA-256 prefix is fine here: rate-limit identity is about bucketing
    (each logged-in user holds one valid token at a time), not
    cryptographic verification. Keeping it short avoids leaking the
    full token hash in Redis keys / logs.
    """
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def user_key(request: Request) -> str:
    """Bucket key for ``/conversations/{id}/messages`` (JWT bearer auth).

    Falls back to IP if no Authorization header — important for tests
    that bypass auth, and a graceful degradation if a malformed bearer
    token ever sneaks past the auth dependency.
    """
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return f"user:{_hash_token(auth.removeprefix('Bearer ').strip())}"
    return f"ip:{get_ip(request)}"


def visitor_key(request: Request) -> str:
    """Bucket key for ``/public/chat/{slug}/sessions/{sid}/messages``.

    Visitors identify via the ``X-Visitor-Id`` header (a localStorage
    UUID v4 in the browser). No header → IP fallback.
    """
    vid = request.headers.get("X-Visitor-Id")
    if vid:
        return f"visitor:{vid}"
    return f"ip:{get_ip(request)}"


def widget_token_key(request: Request) -> str:
    """Bucket key for ``/widget/{token}/sessions/{sid}/messages``.

    Token is in the URL path (3rd segment after ``/api/v1/widget/``).
    No JWT, no visitor header required for rate-limit purposes.
    """
    parts = request.url.path.split("/")
    # /api/v1/widget/{token}/sessions/{sid}/messages
    if len(parts) >= 5 and parts[3] == "widget":
        return f"widget:{parts[4]}"
    return f"ip:{get_ip(request)}"


def ip_key(request: Request) -> str:
    """Per-IP bucket. Always defined; the safety-net layer."""
    return f"ip:{get_ip(request)}"


# Map the limiter's "kind" tag to the corresponding field on
# RateLimitSnapshot. Centralizing avoids a stringly-typed getattr
# ladder and keeps the admin-edited config and the limiter in sync.
_KIND_TO_SNAPSHOT_FIELD = {
    "user": "per_user_per_hour",
    "visitor": "per_visitor_per_hour",
    "widget_token": "per_widget_token_per_hour",
    "ip": "per_ip_per_hour",
}


class ChatRateLimit:
    """Per-request fixed-window rate limiter.

    Counts requests in Redis under ``rl:chat:{identity}:{window_idx}``
    where ``window_idx = floor(now / window_seconds)``. The bucket is
    keyed by the caller-supplied ``key_func`` (see the four module-level
    helpers above).

    The current per-window cap is read on every request via
    ``_resolve_times`` (which consults the config service). Setting
    ``self.times`` (or passing ``times=N`` to the constructor) provides
    a hardcoded override that bypasses the service — used by tests and
    the unit tests that don't want to stand up a DB.

    Fail-open semantics: if ``self.redis.incr`` raises ``RedisError``,
    we log a warning and let the request through. The alternative —
    raising 5xx on Redis outage — would convert a metrics gap into a
    full chat outage, which is strictly worse.
    """

    def __init__(
        self,
        *,
        kind: str,
        window_seconds: int,
        key_func: Callable[[Request], str],
        env_default: int,
        times: int | None = None,
    ):
        if kind not in _KIND_TO_SNAPSHOT_FIELD:
            raise ValueError(f"unknown kind: {kind!r}")
        self.kind = kind
        self.window_seconds = window_seconds
        self.key_func = key_func
        self._env_default = env_default
        # `times` is a per-instance override. If set, it short-circuits
        # the config-service read. None in production.
        self.times: int | None = times
        self.redis = redis_client

    async def _resolve_times(self) -> int:
        """Return the current per-window cap, or 0 to signal "disabled".

        Resolution order:
        1. ``self.times`` override (tests) — wins unconditionally
        2. ``settings.rate_limit_enabled`` env kill-switch → 0
        3. config service ``get_active_config()`` — returns
           ``enabled=False`` → 0, else the per-kind field
        4. on any service failure, fall through to ``env_default`` so
           a Redis blip during a config read doesn't open the floodgates
        """
        if self.times is not None:
            return self.times
        if not settings.rate_limit_enabled:
            return 0
        try:
            snap = await get_active_config()
            if not snap.enabled:
                return 0
            return getattr(snap, _KIND_TO_SNAPSHOT_FIELD[self.kind])
        except Exception as e:
            log.warning("rate limit config read failed, using env default: %s", e)
            return self._env_default

    async def __call__(self, request: Request) -> None:
        times = await self._resolve_times()
        if times <= 0:
            return
        # A bug in the key_func must never 500 the endpoint — fall back
        # to the IP bucket so the worst case is "shared IP gets one
        # bucket" rather than "every request 500s".
        try:
            identity = self.key_func(request)
        except Exception:
            identity = ip_key(request)
        bucket = int(time.time()) // self.window_seconds
        key = f"rl:chat:{identity}:{bucket}"
        try:
            count = await self.redis.incr(key)
            if count == 1:
                # Set expiry only on first increment so subsequent
                # increments don't keep extending the window (fixed
                # window, not sliding).
                await self.redis.expire(key, self.window_seconds)
            if count > times:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f"rate limit exceeded: {times} per {self.window_seconds}s",
                    headers={"Retry-After": str(self.window_seconds)},
                )
        except RedisError as e:
            log.warning("rate limit redis error, failing open: %s", e)


# Pre-configured limiters — instantiated at module import. They reach
# out to the config service on every call (see ``_resolve_times``).
# Tests set ``.times`` to force a trigger without standing up a DB.
chat_user_limit = ChatRateLimit(
    kind="user", window_seconds=3600, key_func=user_key,
    env_default=settings.rate_limit_chat_per_user_per_hour,
)
chat_visitor_limit = ChatRateLimit(
    kind="visitor", window_seconds=3600, key_func=visitor_key,
    env_default=settings.rate_limit_chat_per_visitor_per_hour,
)
chat_widget_limit = ChatRateLimit(
    kind="widget_token", window_seconds=3600, key_func=widget_token_key,
    env_default=settings.rate_limit_chat_per_widget_token_per_hour,
)
chat_ip_limit = ChatRateLimit(
    kind="ip", window_seconds=3600, key_func=ip_key,
    env_default=settings.rate_limit_chat_per_ip_per_hour,
)


# FastAPI Depends wrappers.
#
# FastAPI inspects the *callable* signature passed to ``Depends(...)``.
# When you pass a class instance with a ``__call__`` method, FastAPI
# (depending on version) may try to inject ``__call__``'s named
# parameters as query/body fields rather than resolving ``Request`` as
# the framework-managed singleton. The 422 we'd see is
# "missing field 'request' in query".
#
# Wrapping in a module-level async function whose only parameter is
# ``Request`` is the cleanest way to tell FastAPI: "this dependency
# takes the request, full stop". The wrapper body just delegates to
# the limiter instance — same effect, no signal ambiguity.
async def _chat_user_dep(request: Request) -> None:
    await chat_user_limit(request)


async def _chat_visitor_dep(request: Request) -> None:
    await chat_visitor_limit(request)


async def _chat_widget_dep(request: Request) -> None:
    await chat_widget_limit(request)


async def _chat_ip_dep(request: Request) -> None:
    await chat_ip_limit(request)
