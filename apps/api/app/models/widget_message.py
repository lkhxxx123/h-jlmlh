"""Widget message — chat history scoped to a widget session.

Schema mirrors the main ``messages`` table so the chat jlmlh emits
both flavors with no serialization branching. The role enum is stored
as a string with a CHECK constraint (vs. a PostgreSQL ENUM) to stay
aligned with the existing ``messages.role`` convention.

``widget_messages`` is intentionally separate from ``messages``:
- the widget is unauthenticated and not tied to any user account, so
  reusing ``messages`` would force a sentinel user row, which the user
  rejected ("其实就是创建多 agent 逻辑吧"); see also the conversation
  about role-less ``users`` in the migration rationale.
- cross-conversation history queries (sidebar) never need to scan
  visitor sessions, so the separation also keeps the existing index
  hot.
"""
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint, ForeignKey, Integer, String, Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.widget_session import WidgetSession  # noqa: F401


class WidgetRole(str, Enum):
    user = "user"
    assistant = "assistant"
    system = "system"
    tool = "tool"


class WidgetMessage(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "widget_messages"

    widget_session_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("widget_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    tool_call_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)

    widget_session: Mapped["WidgetSession"] = relationship(
        "WidgetSession", lazy="joined",
    )

    __table_args__ = (
        CheckConstraint(
            "role IN ('user','assistant','system','tool')",
            name="ck_widget_messages_role",
        ),
    )