"""widget agent share link
Revision ID: b3c4d5e6f7a8
Revises: f1a2b3c4d5e6
Create Date: 2026-06-20 04:30:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "b3c4d5e6f7a8"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # widget_agents: public share slug
    op.add_column(
        "widget_agents",
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "widget_agents",
        sa.Column("share_slug", sa.String(length=60), nullable=True),
    )
    op.create_unique_constraint(
        "uq_widget_agents_share_slug", "widget_agents", ["share_slug"],
    )

    # widget_sessions: allow share-link sessions (no token, just agent).
    # We don't drop NOT NULL yet — existing rows still have widget_token_id
    # and would violate the CHECK. Drop NOT NULL in a separate ALTER so we
    # don't touch the existing data.
    op.alter_column("widget_sessions", "widget_token_id", nullable=True)
    op.add_column(
        "widget_sessions",
        sa.Column(
            "widget_agent_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("widget_agents.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_widget_sessions_xor_token_agent",
        "widget_sessions",
        "(widget_token_id IS NOT NULL) <> (widget_agent_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_widget_sessions_xor_token_agent", "widget_sessions", type_="check")
    op.drop_column("widget_sessions", "widget_agent_id")
    op.alter_column("widget_sessions", "widget_token_id", nullable=False)
    op.drop_constraint("uq_widget_agents_share_slug", "widget_agents", type_="unique")
    op.drop_column("widget_agents", "share_slug")
    op.drop_column("widget_agents", "is_public")