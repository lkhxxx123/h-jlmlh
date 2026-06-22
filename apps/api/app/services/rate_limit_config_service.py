"""CRUD + caching for the singleton ``RateLimitConfig`` row.

The chat endpoints call ``get_active_config()`` on every request to
look up the current per-identity caps. Hitting Postgres on every chat
turn would be wasteful — the row is small and changes rarely — so we
cache the parsed config in Redis under ``rl:cfg`` with a short TTL
(``CACHE_TTL_SECONDS``).

**Invalidation**: every ``update()`` call ``DEL``s the cache key
explicitly (no wait for TTL) so the next request re-reads from DB and
sees the new value. This is what "live edit" buys us — admin clicks
Save in the UI and the next inbound chat turn already uses the new cap.

**Fallback**: if Redis is unreachable, the service falls through to a
direct DB read. The cache is an optimization, not a source of truth.

**Snapshot**: ``get_active_config()`` returns a frozen dataclass so
callers can read ``cfg.per_user_per_hour`` etc. without worrying about
mutation.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import redis_client
from app.models.rate_limit_config import RateLimitConfig
from app.schemas.admin import RateLimitConfigUpdate

log = logging.getLogger(__name__)

CACHE_KEY = "rl:cfg"
# Short TTL — admin changes should be live, but a stale value for a
# few seconds is harmless. Explicit invalidation on update is the real
# driver of "immediate effect".
CACHE_TTL_SECONDS = 30


@dataclass(frozen=True)
class RateLimitSnapshot:
    """In-memory view of the current caps. Immutable so the limiter
    can hold onto it across the request without worrying about race
    conditions mid-handler."""
    enabled: bool
    per_user_per_hour: int
    per_visitor_per_hour: int
    per_widget_token_per_hour: int
    per_ip_per_hour: int

    @classmethod
    def from_env(cls) -> "RateLimitSnapshot":
        """Fallback when the DB row is missing (e.g. before the
        migration has run, or in unit tests that bypass DB setup)."""
        return cls(
            enabled=settings.rate_limit_enabled,
            per_user_per_hour=settings.rate_limit_chat_per_user_per_hour,
            per_visitor_per_hour=settings.rate_limit_chat_per_visitor_per_hour,
            per_widget_token_per_hour=settings.rate_limit_chat_per_widget_token_per_hour,
            per_ip_per_hour=settings.rate_limit_chat_per_ip_per_hour,
        )

    @classmethod
    def from_row(cls, row: RateLimitConfig) -> "RateLimitSnapshot":
        return cls(
            enabled=row.enabled,
            per_user_per_hour=row.per_user_per_hour,
            per_visitor_per_hour=row.per_visitor_per_hour,
            per_widget_token_per_hour=row.per_widget_token_per_hour,
            per_ip_per_hour=row.per_ip_per_hour,
        )

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, blob: str) -> "RateLimitSnapshot":
        return cls(**json.loads(blob))


class RateLimitConfigService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session
        self._redis = redis_client

    async def get(self) -> RateLimitSnapshot:
        """Return the current snapshot. Reads the cache first, falls
        through to DB on miss, falls through to env defaults on missing
        row. Always returns SOMETHING — callers never see an exception
        for "no config"."""
        # 1. Cache hit.
        try:
            cached = await self._redis.get(CACHE_KEY)
            if cached:
                return RateLimitSnapshot.from_json(cached)
        except RedisError as e:
            log.warning("rate_limit cache read failed, falling through to DB: %s", e)

        # 2. Cache miss / Redis down → DB.
        row = await self._s.get(RateLimitConfig, 1)
        if row is None:
            # Migration hasn't run, or the operator deleted the row.
            # Use env defaults — never crash the request path.
            snapshot = RateLimitSnapshot.from_env()
        else:
            snapshot = RateLimitSnapshot.from_row(row)

        # 3. Re-populate the cache (best effort — don't fail the
        # request if cache write fails).
        try:
            await self._redis.set(CACHE_KEY, snapshot.to_json(), ex=CACHE_TTL_SECONDS)
        except RedisError as e:
            log.warning("rate_limit cache write failed: %s", e)

        return snapshot

    async def update(
        self, body: RateLimitConfigUpdate, updated_by: str | None,
    ) -> RateLimitSnapshot:
        """Apply a partial update. ``body`` fields with ``None`` are
        left untouched. Validates via DB CHECK constraints.

        After committing, ``DEL`` the cache key so the next request
        re-reads from DB and sees the new value immediately.
        """
        row = await self._s.get(RateLimitConfig, 1)
        if row is None:
            # Auto-seed if somehow missing (e.g. fresh DB without the
            # migration having run yet). This is the same shape as the
            # migration's seed row.
            row = RateLimitConfig(
                id=1,
                enabled=True,
                per_user_per_hour=60,
                per_visitor_per_hour=60,
                per_widget_token_per_hour=600,
                per_ip_per_hour=120,
                updated_by=None,
            )
            self._s.add(row)
            await self._s.flush()

        # PATCH only the fields the operator explicitly sent.
        if body.enabled is not None:
            row.enabled = body.enabled
        if body.per_user_per_hour is not None:
            row.per_user_per_hour = body.per_user_per_hour
        if body.per_visitor_per_hour is not None:
            row.per_visitor_per_hour = body.per_visitor_per_hour
        if body.per_widget_token_per_hour is not None:
            row.per_widget_token_per_hour = body.per_widget_token_per_hour
        if body.per_ip_per_hour is not None:
            row.per_ip_per_hour = body.per_ip_per_hour
        row.updated_by = updated_by
        # SQLAlchemy's onupdate=func.now() would fire on UPDATE;
        # setting it explicitly keeps the test deterministic.
        from datetime import datetime, timezone
        row.updated_at = datetime.now(timezone.utc)

        await self._s.commit()
        await self._s.refresh(row)

        # Invalidate the cache so the next get() re-reads from DB.
        # Best effort — if Redis is down, the cache will expire on its
        # own within CACHE_TTL_SECONDS anyway.
        try:
            await self._redis.delete(CACHE_KEY)
        except RedisError as e:
            log.warning("rate_limit cache invalidate failed: %s", e)

        return RateLimitSnapshot.from_row(row)


# Convenience for callers (the rate limiter) that need a snapshot
# without holding a service instance — fetch via a one-shot async
# session. Kept here so the limiter doesn't need to construct a
# service itself on every request.
async def get_active_config() -> RateLimitSnapshot:
    """Module-level helper: open a fresh session, return the snapshot.

    The rate limiter calls this on every request. We open a short-
    lived session here (instead of injecting via Depends) because the
    limiter is a class-level Depends and doesn't have easy access to
    the request-scoped DB session. The session is closed before this
    function returns, so there's no leak.
    """
    from app.core.db import get_session

    gen = get_session()
    session = await gen.__anext__()
    try:
        return await RateLimitConfigService(session).get()
    finally:
        try:
            await gen.__anext__()
        except StopAsyncIteration:
            pass