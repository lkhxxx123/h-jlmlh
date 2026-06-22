"""Widget session — one chat session per (widget_token, visitor_id).

A visitor is identified by a UUID v4 stored in their browser's
localStorage; the same visitor opening the same site repeatedly sees
the same default session. The partial unique index
``uq_widget_sessions_default_per_visitor`` (PostgreSQL-only) guarantees
exactly one ``is_default = true`` row per (token, visitor).

Share-link mode (visitors hitting ``/chat/{share_slug}``) skips the
token check entirely: ``widget_token_id`` is NULL and
``widget_agent_id`` carries the link. Messages still flow into
``widget_messages`` so the chat history persists across visits from
the same browser (visitor_id is stored in localStorage, just like the
embed flow).

Exactly one of (widget_token_id, widget_agent_id) must be set — the
service layer enforces this on insert; the column-level CHECK
constraint backstops it at the DB.
"""
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.widget_agent import WidgetAgent  # noqa: F401
from app.models.widget_token import WidgetToken  # noqa: F401


class WidgetSession(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "widget_sessions"

    widget_token_id: Mapped["UUID | None"] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("widget_tokens.id", ondelete="CASCADE"),
        nullable=True,
    )
    widget_agent_id: Mapped["UUID | None"] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("widget_agents.id", ondelete="CASCADE"),
        nullable=True,
    )
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="新会话")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    widget_token: Mapped["WidgetToken | None"] = relationship("WidgetToken", lazy="joined")
    widget_agent: Mapped["WidgetAgent | None"] = relationship("WidgetAgent", lazy="joined")

    __table_args__ = (
        CheckConstraint(
            "(widget_token_id IS NOT NULL) <> (widget_agent_id IS NOT NULL)",
            name="ck_widget_sessions_xor_token_agent",
        ),
    )