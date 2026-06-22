"""Rate limit config — singleton row, admin-editable at runtime.

One global config governs all three LLM endpoints (chat / public share
/ widget embed). Admin flips the values from ``/admin/settings`` and
the change takes effect immediately: ``RateLimitConfigService`` caches
the row in Redis and explicitly invalidates the cache on every PUT, so
the next request after an update reads the new value.

The four ``per_*_per_hour`` integers drive the per-identity buckets in
``app.core.rate_limit``. ``enabled`` is the runtime kill switch — the
env ``RATE_LIMIT_ENABLED`` is still honored as the emergency off-switch
(see ``ChatRateLimit.__call__``).

The ``id = 1`` CHECK constraint is what makes this a singleton. There
is exactly one row, ever. Seeding happens in the migration; subsequent
CRUD is update-only.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Integer, func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RateLimitConfig(Base):
    __tablename__ = "rate_limit_config"

    # Singleton — id is always 1. Enforced at the DB level by the
    # CHECK constraint below; the service layer also relies on this.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)

    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true",
    )
    per_user_per_hour: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default="60",
    )
    per_visitor_per_hour: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default="60",
    )
    per_widget_token_per_hour: Mapped[int] = mapped_column(
        Integer, nullable=False, default=600, server_default="600",
    )
    per_ip_per_hour: Mapped[int] = mapped_column(
        Integer, nullable=False, default=120, server_default="120",
    )

    # Who last updated — purely informational; SET NULL on user delete so
    # the config never cascades.
    updated_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_rate_limit_config_singleton"),
        CheckConstraint("per_user_per_hour >= 1", name="ck_rate_limit_per_user_min"),
        CheckConstraint(
            "per_visitor_per_hour >= 1", name="ck_rate_limit_per_visitor_min",
        ),
        CheckConstraint(
            "per_widget_token_per_hour >= 1", name="ck_rate_limit_per_widget_min",
        ),
        CheckConstraint("per_ip_per_hour >= 1", name="ck_rate_limit_per_ip_min"),
    )