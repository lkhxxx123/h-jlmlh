"""Admin-managed agent templates. A template bundles a system prompt, default
model, optional knowledge base, a set of LLM sources, and a set of MCP
servers. Conversations bind to a template (FK, nullable — null means use the
static default)."""
from uuid import UUID
from typing import Any

from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.knowledge_base import KnowledgeBase  # noqa: F401  -- relationship resolution
from app.models.llm_source import LlmSource, agent_template_llm_sources  # noqa: F401
from app.models.mcp_server import McpServer, agent_template_mcp_servers  # noqa: F401


class AgentTemplate(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "agent_templates"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    system_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    knowledge_base_id: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="SET NULL"),
        nullable=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # JSONB for future flags (e.g. {"max_tokens": 1024, "temperature": 0.7})
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    knowledge_base: Mapped["KnowledgeBase | None"] = relationship("KnowledgeBase", lazy="joined")
    llm_sources: Mapped[list["LlmSource"]] = relationship(
        "LlmSource", secondary=agent_template_llm_sources, lazy="selectin",
    )
    mcp_servers: Mapped[list["McpServer"]] = relationship(
        "McpServer", secondary=agent_template_mcp_servers, lazy="selectin",
    )

    __table_args__ = (UniqueConstraint("name", name="uq_agent_templates_name"),)
