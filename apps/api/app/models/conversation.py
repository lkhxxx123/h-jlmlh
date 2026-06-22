from sqlalchemy import String, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.message import Message  # noqa: F401  -- needed for relationship resolution
from app.models.agent_template import AgentTemplate  # noqa: F401  -- relationship resolution


class Conversation(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "conversations"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New conversation")
    model: Mapped[str] = mapped_column(String(100), nullable=False, default="gpt-4o-mini")
    system_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Nullable: null means "use static default" (chat_default prompt,
    # static MCP_SERVERS dict). Set by admin via the templates API.
    agent_template_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_templates.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )

    messages: Mapped[list["Message"]] = relationship(
        Message, back_populates="conversation", cascade="all, delete-orphan",
        order_by="Message.created_at",
    )
    agent_template: Mapped["AgentTemplate | None"] = relationship("AgentTemplate", lazy="joined")
