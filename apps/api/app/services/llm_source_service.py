# app/services/llm_source_service.py
"""CRUD on LlmSource rows + idempotent env→DB seed.

Same shape as `knowledge_base_service.py`: api_key is Fernet-encrypted
at rest, GET responses only expose `has_api_key`.

The `seed_from_env` helper runs on app startup (see app.main lifespan)
and seeds one row per provider that has env credentials but no DB
source yet. Idempotent — re-running on every boot is a no-op once the
DB has at least one row per provider.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import encrypt
from app.models.llm_source import LlmSource
from app.schemas.admin import LlmSourceCreate, LlmSourceUpdate


class LlmSourceNotFound(Exception):
    pass


class LlmSourceNameTaken(Exception):
    pass


class LlmSourceService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_all(self) -> list[LlmSource]:
        result = await self._s.scalars(
            select(LlmSource).order_by(LlmSource.created_at.desc())
        )
        return list(result)

    async def get(self, source_id: UUID | str) -> LlmSource:
        sid = source_id if isinstance(source_id, UUID) else UUID(str(source_id))
        src = await self._s.get(LlmSource, sid)
        if src is None:
            raise LlmSourceNotFound(str(sid))
        return src

    async def create(self, body: LlmSourceCreate) -> LlmSource:
        existing = await self._s.scalar(
            select(LlmSource).where(LlmSource.name == body.name)
        )
        if existing is not None:
            raise LlmSourceNameTaken(body.name)
        src = LlmSource(
            name=body.name,
            provider=body.provider,
            api_key_enc=encrypt(body.api_key),
            base_url=body.base_url,
            default_model=body.default_model,
            weight=body.weight,
            enabled=body.enabled,
        )
        self._s.add(src)
        await self._s.commit()
        await self._s.refresh(src)
        return src

    async def update(
        self, source_id: UUID | str, body: LlmSourceUpdate,
    ) -> LlmSource:
        src = await self.get(source_id)
        for field in ("name", "provider", "base_url", "default_model", "weight", "enabled"):
            value = getattr(body, field)
            if value is not None:
                setattr(src, field, value)
        # Triple-state api_key: None = leave, "" = clear, non-empty = replace.
        if body.api_key is not None:
            src.api_key_enc = encrypt(body.api_key) if body.api_key else None
        # reset_health wipes all the health stats + circuit-breaker state.
        # Useful when an admin rotates a key and wants to immediately
        # forget the previous one's failures.
        if body.reset_health:
            src.success_count = 0
            src.failure_count = 0
            src.consecutive_failures = 0
            src.circuit_open_until = None
            src.last_error = None
        await self._s.commit()
        await self._s.refresh(src)
        return src

    async def delete(self, source_id: UUID | str) -> None:
        src = await self.get(source_id)
        await self._s.delete(src)
        await self._s.commit()


# ----- env→DB migration seed -----

async def seed_from_env(session: AsyncSession, settings: Settings) -> dict[str, str]:
    """Idempotent: for each provider that has env credentials but no DB
    source yet, insert one `{provider}-default` row.

    Returns the mapping of provider → created source name, so the caller
    can log what was done (or what was skipped). Re-running this on every
    app boot is safe — existing rows are left alone."""
    seeded: dict[str, str] = {}

    candidates: list[tuple[str, str, str | None, str | None]] = [
        # (provider, default_name, env_api_key, env_default_model, env_base_url)
        # env_base_url is anthropic-only.
    ]

    if settings.openai_api_key:
        candidates.append((
            "openai", "openai-default",
            settings.openai_api_key, settings.openai_default_model, None,
        ))
    if settings.anthropic_api_key:
        candidates.append((
            "anthropic", "anthropic-default",
            settings.anthropic_api_key, settings.anthropic_default_model,
            settings.anthropic_base_url,
        ))

    for provider, default_name, api_key, default_model, base_url in candidates:
        existing = await session.scalar(
            select(LlmSource).where(LlmSource.provider == provider)
        )
        if existing is not None:
            # Provider already has at least one DB source — skip. Admins
            # who delete their env-seeded row will get it recreated on
            # next boot ONLY if no other source for that provider exists.
            continue
        src = LlmSource(
            name=default_name,
            provider=provider,
            api_key_enc=encrypt(api_key),
            base_url=base_url,
            default_model=default_model,
            weight=1,
            enabled=True,
        )
        session.add(src)
        seeded[provider] = default_name

    if seeded:
        await session.commit()

    return seeded