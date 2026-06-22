# app/api/deps_widget.py
"""Auth dependencies for the public widget endpoints.

``X-Widget-Token`` is the site-level API key issued from the admin
console; ``X-Visitor-Id`` is a UUID v4 minted in the visitor's browser
localStorage. Together they scope every request to one (site, browser)
pair. Neither is a user credential — there is no signup, no password,
no session cookie.

We deliberately do NOT depend on ``app.api.deps.AdminUser`` /
``get_current_user`` here: widget visitors are anonymous, and the
admin auth path is for the management UI only. Mixing them would
either pollute the user table or open the admin endpoints to anyone
holding a widget token.

The dependency returns ``(WidgetToken, str)`` so callers can stamp
``last_used_at`` after the request succeeds.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.models.widget_token import WidgetToken
from app.services.widget_token_service import WidgetTokenService


async def get_widget_identity(
    x_widget_token: str = Header(..., alias="X-Widget-Token"),
    x_visitor_id: str = Header(..., alias="X-Visitor-Id"),
    session: AsyncSession = Depends(get_session),
) -> tuple[WidgetToken, str]:
    """Resolve a presented (token, visitor) pair to ``(WidgetToken, visitor_id)``.

    Returns 400 for malformed visitor ids (must be a UUID — we don't
    want non-UUID values leaking into the partial-unique index). Returns
    401 for unknown or disabled tokens. Disabled tokens are deliberately
    treated as "unknown" so the response doesn't leak which tokens
    exist (admin can probe otherwise).
    """
    # Visitor id format check: must be a UUID. The DB column is str(64),
    # but everything downstream assumes UUID for clarity.
    try:
        UUID(x_visitor_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "X-Visitor-Id must be a UUID v4",
        )

    svc = WidgetTokenService(session)
    token_row = await svc.verify(x_widget_token)
    if token_row is None or not token_row.enabled:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "invalid or disabled widget token",
        )
    return token_row, x_visitor_id