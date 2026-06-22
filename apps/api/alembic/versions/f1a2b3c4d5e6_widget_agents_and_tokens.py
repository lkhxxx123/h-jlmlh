"""add widget agents, tokens, sessions, messages tables.

Six new tables for the embeddable widget feature:

- ``widget_agents`` — independent agent config (system_prompt, model,
  KB, m2m llm_sources, m2m mcp_servers). Mirrors ``agent_templates`` in
  shape but is intentionally a separate resource: widget visitors get a
  different config surface from logged-in users, and admin shouldn't be
  able to mutate a widget agent by editing a shared template.
- ``widget_tokens`` — site-level API keys. ``token_plain`` stores the
  plaintext admin sees directly; we deliberately skip Fernet here per
  user feedback ("token 一直明文"). The verify path is an O(N) scan over
  enabled tokens, which is fine at admin scale.
- ``widget_agent_llm_sources`` / ``widget_agent_mcp_servers`` — m2m
  association tables, mirroring ``agent_template_llm_sources`` /
  ``agent_template_mcp_servers`` so the per-agent subset feature
  applies symmetrically.
- ``widget_sessions`` — per (token, visitor_id) chat sessions, with a
  partial unique index enforcing one default session per visitor.
- ``widget_messages`` — chat history scoped to widget sessions, schema
  parallel to ``messages`` so the jlmlh produces both flavors with no
  shape change.

Revision ID: f1a2b3c4d5e6
Revises: e5f6a7b8c9d0
Create Date: 2026-06-20 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID


# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # widget_agents — independent agent config for the embeddable widget.
    op.create_table(
        "widget_agents",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("system_prompt", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("knowledge_base_id", UUID(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("config", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("name", name="uq_widget_agents_name"),
    )

    # widget_tokens — site-level API keys. token_plain is the plaintext
    # admin sees; we deliberately skip Fernet here per user request
    # ("token 一直明文"). Verify is an O(N) scan over enabled tokens,
    # fine at admin scale.
    op.create_table(
        "widget_tokens",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("token_plain", sa.String(length=64), nullable=False),
        sa.Column("site_url", sa.String(length=500), nullable=True),
        sa.Column("widget_agent_id", UUID(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", UUID(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("session_count", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["widget_agent_id"], ["widget_agents.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("name", name="uq_widget_tokens_name"),
        sa.UniqueConstraint("token_plain", name="uq_widget_tokens_token_plain"),
    )

    # m2m: widget_agent ↔ llm_source. No `enabled` column — mirror
    # ``agent_template_llm_sources`` since LLM source enabled state lives
    # on the source row itself.
    op.create_table(
        "widget_agent_llm_sources",
        sa.Column("widget_agent_id", UUID(), nullable=False),
        sa.Column("llm_source_id", UUID(), nullable=False),
        sa.PrimaryKeyConstraint("widget_agent_id", "llm_source_id"),
        sa.ForeignKeyConstraint(["widget_agent_id"], ["widget_agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["llm_source_id"], ["llm_sources.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_widget_agent_llm_sources_llm_source_id",
        "widget_agent_llm_sources",
        ["llm_source_id"],
        unique=False,
    )

    # m2m: widget_agent ↔ mcp_server with per-server `enabled` toggle so
    # admin can attach a server but turn it off for one specific widget.
    op.create_table(
        "widget_agent_mcp_servers",
        sa.Column("widget_agent_id", UUID(), nullable=False),
        sa.Column("mcp_server_id", UUID(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.PrimaryKeyConstraint("widget_agent_id", "mcp_server_id"),
        sa.ForeignKeyConstraint(["widget_agent_id"], ["widget_agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["mcp_server_id"], ["mcp_servers.id"], ondelete="CASCADE"),
    )

    # widget_sessions — per (widget_token_id, visitor_id) chat sessions.
    op.create_table(
        "widget_sessions",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("widget_token_id", UUID(), nullable=False),
        sa.Column("visitor_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False, server_default="新会话"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["widget_token_id"], ["widget_tokens.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_widget_sessions_widget_token_id_visitor_id",
        "widget_sessions",
        ["widget_token_id", "visitor_id"],
        unique=False,
    )
    # Partial unique: at most one default session per (token, visitor).
    # PostgreSQL-only; the test suite uses sqlite, which silently accepts
    # the clause but doesn't enforce it. Production enforces.
    op.create_index(
        "uq_widget_sessions_default_per_visitor",
        "widget_sessions",
        ["widget_token_id", "visitor_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )

    # widget_messages — chat history scoped to widget sessions. Shape
    # mirrors ``messages`` so the jlmlh emits both flavors with no
    # serialization branching.
    op.create_table(
        "widget_messages",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("widget_session_id", UUID(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_calls", JSONB(), nullable=True),
        sa.Column("tool_call_id", sa.String(length=100), nullable=True),
        sa.Column("tokens_in", sa.Integer(), nullable=True),
        sa.Column("tokens_out", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["widget_session_id"], ["widget_sessions.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "role IN ('user','assistant','system','tool')",
            name="ck_widget_messages_role",
        ),
    )
    op.create_index(
        "ix_widget_messages_widget_session_id_created_at",
        "widget_messages",
        ["widget_session_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_widget_messages_widget_session_id_created_at", table_name="widget_messages")
    op.drop_table("widget_messages")
    op.drop_index("uq_widget_sessions_default_per_visitor", table_name="widget_sessions")
    op.drop_index("ix_widget_sessions_widget_token_id_visitor_id", table_name="widget_sessions")
    op.drop_table("widget_sessions")
    op.drop_table("widget_agent_mcp_servers")
    op.drop_index("ix_widget_agent_llm_sources_llm_source_id", table_name="widget_agent_llm_sources")
    op.drop_table("widget_agent_llm_sources")
    op.drop_table("widget_tokens")
    op.drop_table("widget_agents")