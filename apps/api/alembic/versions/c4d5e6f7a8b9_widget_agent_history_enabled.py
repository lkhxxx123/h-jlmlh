"""widget agent history toggle

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-06-20 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "c4d5e6f7a8b9"
down_revision = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # widget_agents: opt-out switch for conversation history. Default
    # true (server_default) keeps existing rows on the current behavior;
    # new agents inherit the same default. Admin flips to false for
    # ephemeral / no-persistence deployments — the public share backend
    # then skips message writes and history loading, but still creates
    # sessions so visitor counts stay accurate.
    op.add_column(
        "widget_agents",
        sa.Column(
            "history_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("widget_agents", "history_enabled")
