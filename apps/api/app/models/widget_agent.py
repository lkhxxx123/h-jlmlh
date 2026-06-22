"""Widget agent — independent agent config for the embeddable widget.

Mirrors ``agent_templates`` in shape (system_prompt / model / KB / m2m
llm_sources / m2m mcp_servers) but is intentionally a separate resource:
widget visitors see a different config surface from logged-in users, and
admin shouldn't be able to mutate a widget agent by editing a shared
template. The shape mirror keeps ``app.agents.views.build_*_view``
factories trivial — both flavors project into the same ``AgentView``.

The m2m join tables live in this module (rather than next to the target
models) because they're widget-scoped: ``widget_agent_llm_sources`` has
no consumer outside the widget feature, so colocating keeps the
dependency surface readable.
"""
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, Column, ForeignKey, Index, String, Table, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPkMixin
from app.models.knowledge_base import KnowledgeBase  # noqa: F401  -- relationship resolution
from app.models.llm_source import LlmSource  # noqa: F401
from app.models.mcp_server import McpServer  # noqa: F401


# m2m: which LLM sources does this widget agent attach? No `enabled`
# column — the LLM source's own `enabled` flag already gates selection,
# and the existing ``agent_template_llm_sources`` precedent confirms the
# pattern works without a per-link toggle.
widget_agent_llm_sources = Table(
    "widget_agent_llm_sources",
    Base.metadata,
    Column(
        "widget_agent_id",
        UUID(as_uuid=True),
        ForeignKey("widget_agents.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "llm_source_id",
        UUID(as_uuid=True),
        ForeignKey("llm_sources.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


# m2m: which MCP servers does this widget agent attach? Per-server
# `enabled` toggle so admin can attach a server but switch it off for
# one specific widget without removing the link.
widget_agent_mcp_servers = Table(
    "widget_agent_mcp_servers",
    Base.metadata,
    Column(
        "widget_agent_id",
        UUID(as_uuid=True),
        ForeignKey("widget_agents.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "mcp_server_id",
        UUID(as_uuid=True),
        ForeignKey("mcp_servers.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("enabled", Boolean, nullable=False, default=True),
)


class WidgetAgent(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "widget_agents"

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
    # Public share link: when ``is_public`` is true, anyone can hit
    # ``/chat/{share_slug}`` and chat with this agent without logging in
    # or holding a widget_token. ``share_slug`` is admin-overridable;
    # the service layer auto-derives a unique slug from ``name`` on
    # create if the admin leaves it blank.
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    share_slug: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # When true (the default), visitor messages are persisted and prior
    # history is loaded into the LLM context for every turn. When false
    # the agent is effectively ephemeral: sessions are still created
    # (so the admin can count visitors) but no user/assistant message
    # is ever written, and each turn runs with only the system prompt
    # and the current user message. The session/message-list endpoints
    # still work — they just return empty for non-persisting agents.
    history_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true"),
    )
    # JSONB for future flags (e.g. {"max_tokens": 1024, "temperature": 0.7}).
    # Mirrors agent_templates.config so the jlmlh can read either flavor
    # uniformly via AgentView.
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    knowledge_base: Mapped["KnowledgeBase | None"] = relationship("KnowledgeBase", lazy="joined")
    llm_sources: Mapped[list["LlmSource"]] = relationship(
        "LlmSource", secondary=widget_agent_llm_sources, lazy="selectin",
    )
    mcp_servers: Mapped[list["McpServer"]] = relationship(
        "McpServer", secondary=widget_agent_mcp_servers, lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("name", name="uq_widget_agents_name"),
        UniqueConstraint("share_slug", name="uq_widget_agents_share_slug"),
    )