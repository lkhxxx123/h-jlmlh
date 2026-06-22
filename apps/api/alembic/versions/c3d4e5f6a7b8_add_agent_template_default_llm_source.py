"""add agent_templates.default_llm_source_id (nullable FK to llm_sources).

Lets an admin pin a specific LlmSource to a template so all conversations
on that template use that source (with weighted-pool fallback when the
pinned source is unhealthy).

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-06-19 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable FK — no backfill needed. Existing agent_templates rows
    # stay at default_llm_source_id=NULL (weighted pool behavior).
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
    # Composite lookup "give me templates pinned to source X" is the only
    # query path that benefits from an index; with a few templates this
    # is rarely hot, but the column read pattern matches knowledge_base_id
    # which is also indexed.
    op.create_index(
        op.f("ix_agent_templates_default_llm_source_id"),
        "agent_templates",
        ["default_llm_source_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_templates_default_llm_source_id"), table_name="agent_templates")
    op.drop_constraint(
        "fk_agent_templates_default_llm_source_id",
        "agent_templates",
        type_="foreignkey",
    )
    op.drop_column("agent_templates", "default_llm_source_id")
