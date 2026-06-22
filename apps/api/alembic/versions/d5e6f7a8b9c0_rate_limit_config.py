"""rate limit config (singleton)

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-06-21 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "d5e6f7a8b9c0"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Singleton row — exactly one config row at id=1, enforced by a
    # CHECK constraint. The API treats this as global rate-limit config
    # (no per-tenant overrides in this iteration). Defaults match the
    # env-based values from config.py so a freshly migrated DB behaves
    # identically to the env-only fallback before this migration.
    op.create_table(
        "rate_limit_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("per_user_per_hour", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("per_visitor_per_hour", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("per_widget_token_per_hour", sa.Integer(), nullable=False, server_default="600"),
        sa.Column("per_ip_per_hour", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("updated_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_rate_limit_config_singleton"),
        sa.CheckConstraint("per_user_per_hour >= 1", name="ck_rate_limit_per_user_min"),
        sa.CheckConstraint("per_visitor_per_hour >= 1", name="ck_rate_limit_per_visitor_min"),
        sa.CheckConstraint("per_widget_token_per_hour >= 1", name="ck_rate_limit_per_widget_min"),
        sa.CheckConstraint("per_ip_per_hour >= 1", name="ck_rate_limit_per_ip_min"),
    )
    # Seed the singleton row. ON CONFLICT keeps the migration idempotent
    # in case the operator ran the upgrade twice (e.g. after a partial
    # failure on a multi-step deploy).
    op.execute(
        "INSERT INTO rate_limit_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING"
    )


def downgrade() -> None:
    op.drop_table("rate_limit_config")