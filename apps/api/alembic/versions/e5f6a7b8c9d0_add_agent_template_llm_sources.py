"""add agent_template_llm_sources association table.

Many-to-many join table for the new per-agent LLM source subset feature.
When a template has N sources attached, its per-turn sticky distribution
only picks from those N; an empty attach list falls back to the global
pool (existing behavior, no data backfill required — the table starts
empty so all existing templates naturally use the global pool).

No data migration: existing agent_template rows have zero attached
sources, which the chat_service treats as "no restriction → global pool".
The composite PK indexes both lookup directions on the agent_template_id
side; we add an explicit index on llm_source_id so the reverse-direction
query (admin UI listing "which templates use this source?") is also cheap.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-06-19 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Mirror the shape of `agent_template_mcp_servers` from
    # a2b3c4d5e6f7_admin_tables.py:78-87. No `enabled` column — the
    # LLM-source equivalent is just the attach itself (source.enabled
    # already gates it).
    op.create_table(
        "agent_template_llm_sources",
        sa.Column("agent_template_id", sa.UUID(), nullable=False),
        sa.Column("llm_source_id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("agent_template_id", "llm_source_id"),
        sa.ForeignKeyConstraint(
            ["agent_template_id"], ["agent_templates.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["llm_source_id"], ["llm_sources.id"], ondelete="CASCADE",
        ),
    )
    # Composite PK only indexes (agent_template_id, llm_source_id) in that
    # order. The reverse direction (which templates attach a given source)
    # is a sequential scan without this. The MCP table omits it because
    # nothing reads that direction; the LLM source admin UI might.
    op.create_index(
        "ix_agent_template_llm_sources_llm_source_id",
        "agent_template_llm_sources",
        ["llm_source_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_template_llm_sources_llm_source_id",
        table_name="agent_template_llm_sources",
    )
    op.drop_table("agent_template_llm_sources")