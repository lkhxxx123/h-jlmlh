"""drop agent_templates.default_llm_source_id.

Reverses the per-template LLM source pin feature. The chat pipeline now
uses per-turn sticky source selection (one source per Q&A turn, all LLM
calls within the turn stick to it; next turn picks independently) — see
`app/llm/router.py:ResilientChatModel._pick_for_attempt`. There is no
longer a need for a template-level pin column.

No data backfill needed: every existing row had `default_llm_source_id`
NULL (the feature was just shipped and never pinned in this DB), and the
column itself is being dropped entirely.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-06-19 19:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Drop in reverse order of creation: index → FK → column. Match the
    # existing migration's downgrade so the names line up exactly.
    op.drop_index(op.f("ix_agent_templates_default_llm_source_id"), table_name="agent_templates")
    op.drop_constraint(
        "fk_agent_templates_default_llm_source_id",
        "agent_templates",
        type_="foreignkey",
    )
    op.drop_column("agent_templates", "default_llm_source_id")


def downgrade() -> None:
    # Mirror the add migration so downgrade re-introduces the pin feature
    # in the same shape it originally had.
    from sqlalchemy.dialects.postgresql import UUID
    op.add_column(
        "agent_templates",
        sa.Column("default_llm_source_id", UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_agent_templates_default_llm_source_id",
        "agent_templates", "llm_sources",
        ["default_llm_source_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_agent_templates_default_llm_source_id"),
        "agent_templates",
        ["default_llm_source_id"],
        unique=False,
    )
