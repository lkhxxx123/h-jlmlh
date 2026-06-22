"""add admin tables (mcp_servers, knowledge_bases, agent_templates) and
conversation.agent_template_id FK.

Revision ID: a2b3c4d5e6f7
Revises: a1b2c3d4e5f6
Create Date: 2026-06-18 12:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


# revision identifiers, used by Alembic.
revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Knowledge bases — refs to external RAG / search APIs.
    op.create_table(
        "knowledge_bases",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("api_url", sa.String(length=500), nullable=False),
        sa.Column("api_key_enc", sa.Text(), nullable=True),
        sa.Column("response_format", sa.String(length=50), nullable=False, server_default="auto"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_knowledge_bases_name"),
    )

    # MCP servers — config for spawning stdio subprocesses or hitting
    # remote endpoints. env / api_key fields are Fernet-encrypted at rest.
    op.create_table(
        "mcp_servers",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("transport", sa.String(length=20), nullable=False),
        sa.Column("command", sa.String(length=500), nullable=True),
        sa.Column("args", JSONB(), nullable=True),
        sa.Column("env_enc", JSONB(), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("headers", JSONB(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("health_status", sa.String(length=20), nullable=False, server_default="unknown"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_mcp_servers_name"),
    )

    # Agent templates — bundle system prompt + model + KB + MCP servers.
    op.create_table(
        "agent_templates",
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
        sa.UniqueConstraint("name", name="uq_agent_templates_name"),
    )

    # Many-to-many: which MCP servers are attached to which template.
    op.create_table(
        "agent_template_mcp_servers",
        sa.Column("agent_template_id", UUID(), nullable=False),
        sa.Column("mcp_server_id", UUID(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.PrimaryKeyConstraint("agent_template_id", "mcp_server_id"),
        sa.ForeignKeyConstraint(["agent_template_id"], ["agent_templates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["mcp_server_id"], ["mcp_servers.id"], ondelete="CASCADE"),
    )

    # Conversation can bind to a template. Nullable so existing rows still
    # work; null means "use the static default" (chat_default prompt,
    # static MCP_SERVERS dict).
    op.add_column(
        "conversations",
        sa.Column("agent_template_id", UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_conversations_agent_template_id",
        "conversations", "agent_templates",
        ["agent_template_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_conversations_agent_template_id"),
        "conversations", ["agent_template_id"], unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_conversations_agent_template_id"), table_name="conversations")
    op.drop_constraint("fk_conversations_agent_template_id", "conversations", type_="foreignkey")
    op.drop_column("conversations", "agent_template_id")
    op.drop_table("agent_template_mcp_servers")
    op.drop_table("agent_templates")
    op.drop_table("mcp_servers")
    op.drop_table("knowledge_bases")
