# app/services/widget_token_service.py
"""CRUD on ``WidgetToken`` rows + token verification.

Per user direction the ``token_plain`` column stores the plaintext
admin sees ("token 一直明文"). The verify path therefore is an O(N)
scan over enabled tokens comparing plaintext equality — fine at admin
scale (the set is small) and skips an encrypt/decrypt round-trip on
every chat request.

Rotation regenerates ``token_plain`` in place; the token row id stays
the same so existing sessions / messages FK rows aren't disturbed.
Old token plaintexts immediately stop working because the next verify
compares against the new plaintext.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.widget_token import WidgetToken


class WidgetTokenNotFound(Exception):
    pass


class WidgetTokenNameTaken(Exception):
    pass


def _new_token_plain() -> str:
    """Generate a 43-char URL-safe token.

    ``secrets.token_urlsafe(32)`` → 32 random bytes → 43-char base64url
    string. Long enough that brute-forcing against the verify scan is
    infeasible (256 bits of entropy).
    """
    return secrets.token_urlsafe(32)


class WidgetTokenService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_all(self) -> list[WidgetToken]:
        result = await self._s.scalars(
            select(WidgetToken).order_by(WidgetToken.created_at.desc())
        )
        return list(result)

    async def get(self, token_id: UUID | str) -> WidgetToken:
        tid = token_id if isinstance(token_id, UUID) else UUID(str(token_id))
        t = await self._s.get(WidgetToken, tid)
        if t is None:
            raise WidgetTokenNotFound(str(tid))
        return t

    async def create(self, body, *, created_by: UUID | None = None) -> WidgetToken:
        existing = await self._s.scalar(
            select(WidgetToken).where(WidgetToken.name == body.name)
        )
        if existing is not None:
            raise WidgetTokenNameTaken(body.name)
        t = WidgetToken(
            name=body.name,
            token_plain=_new_token_plain(),
            site_url=body.site_url,
            widget_agent_id=body.widget_agent_id,
            enabled=body.enabled,
            created_by=created_by,
        )
        self._s.add(t)
        await self._s.commit()
        await self._s.refresh(t)
        return t

    async def update(self, token_id: UUID | str, body) -> WidgetToken:
        t = await self.get(token_id)
        for field in ("name", "site_url", "enabled"):
            value = getattr(body, field)
            if value is not None:
                setattr(t, field, value)
        if "widget_agent_id" in body.model_fields_set:
            t.widget_agent_id = body.widget_agent_id
        await self._s.commit()
        await self._s.refresh(t)
        return t

    async def delete(self, token_id: UUID | str) -> None:
        t = await self.get(token_id)
        await self._s.delete(t)
        await self._s.commit()

    async def rotate(self, token_id: UUID | str) -> WidgetToken:
        """Regenerate ``token_plain``. Old plaintext stops working
        immediately; FK references from sessions/messages are untouched
        because the row id is preserved."""
        t = await self.get(token_id)
        t.token_plain = _new_token_plain()
        await self._s.commit()
        await self._s.refresh(t)
        return t

    async def verify(self, plain: str) -> WidgetToken | None:
        """Resolve a presented plaintext to its token row, or None.

        Scans enabled tokens and compares plaintext equality. Returns
        None for unknown / disabled tokens; the route layer maps that
        to a 401.
        """
        if not plain:
            return None
        result = await self._s.scalars(
            select(WidgetToken).where(WidgetToken.enabled.is_(True))
        )
        for t in result.all():
            if secrets.compare_digest(t.token_plain, plain):
                return t
        return None

    async def touch(self, token_id: UUID | str) -> None:
        """Bump ``session_count`` + ``last_used_at``. Fire-and-forget;
        callers don't await this in the request hot path."""
        tid = token_id if isinstance(token_id, UUID) else UUID(str(token_id))
        await self._s.execute(
            update(WidgetToken)
            .where(WidgetToken.id == tid)
            .values(
                session_count=WidgetToken.session_count + 1,
                last_used_at=datetime.now(timezone.utc),
            )
        )
        await self._s.commit()