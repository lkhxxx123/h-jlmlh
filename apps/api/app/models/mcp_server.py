"""MCP server config — admin-managed. Each row describes one MCP server
(stdio subprocess or HTTP/SSE endpoint) that an agent template can attach.

Lifespan / process management lives in app.mcp.loader; this model is
just the persistent config + its many-to-many join table."""
from typing import Any

from sqlalchemy import Boolean, Column, ForeignKey, String, Table, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


# Many-to-many join table: which MCP servers does a template use?
agent_template_mcp_servers = Table(
    "agent_template_mcp_servers",
    Base.metadata,
    Column(
        "agent_template_id",
        UUID(as_uuid=True),
        ForeignKey("agent_templates.id", ondelete="CASCADE"),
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


class McpServer(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "mcp_servers"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # "stdio" = spawn subprocess, "sse" or "http" = remote endpoint
    transport: Mapped[str] = mapped_column(String(20), nullable=False)
    # For stdio: subprocess command + args
    command: Mapped[str | None] = mapped_column(String(500), nullable=True)
    args: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # Encrypted env dict passed to the subprocess (decrypted on load).
    # Each entry is {"name": "API_KEY", "value_enc": "<ciphertext>"}
    env_enc: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    # For sse/http: remote URL
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    headers: Mapped[dict[str, str] | None] = mapped_column(JSONB, nullable=True)

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Health is updated by a future background worker (out of scope this
    # session). Schema is in place so we don't need a migration later.
    health_status: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
