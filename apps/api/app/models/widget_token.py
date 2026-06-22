"""Widget token — site-level API key for the embeddable widget.

Each token binds a third-party site to one ``WidgetAgent``. The visitor
uses ``X-Widget-Token: <token_plain>`` to authenticate every request;
the server scans enabled tokens (O(N) at admin scale) and matches
``token_plain``.

``token_plain`` is stored verbatim by user request ("token 一直明文");
we deliberately skip Fernet here because admin must read the value on
every list/edit screen, and the column otherwise does nothing. If a
compliance review later requires at-rest encryption, drop in
``app.core.crypto`` and ``token_enc`` can sit alongside.

ON DELETE RESTRICT on ``widget_agent_id`` prevents accidentally
orphaning live tokens when an agent is deleted: admin must delete or
rebind the tokens first. CASCADE on ``sessions`` /
``messages`` ensures revoke-and-delete cleans up visitor data.
"""
from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.user import User  # noqa: F401  -- relationship resolution
from app.models.widget_agent import WidgetAgent  # noqa: F401


class WidgetToken(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "widget_tokens"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_plain: Mapped[str] = mapped_column(String(64), nullable=False)
    site_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    widget_agent_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("widget_agents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    session_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    widget_agent: Mapped["WidgetAgent"] = relationship("WidgetAgent", lazy="joined")
    creator: Mapped["User | None"] = relationship("User", lazy="joined")

    __table_args__ = (
        UniqueConstraint("name", name="uq_widget_tokens_name"),
        UniqueConstraint("token_plain", name="uq_widget_tokens_token_plain"),
    )