"""add llm_sources table (admin-managed LLM provider credentials with
runtime retry / circuit breaker health stats).

Revision ID: b2c3d4e5f6a7
Revises: a2b3c4d5e6f7
Create Date: 2026-06-19 12:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # LLM sources — one row per upstream (provider, credential, model)
    # the chat pipeline can use. The router picks one per request via
    # weighted random selection, retries on transient errors by switching
    # source, and opens the circuit after N consecutive failures.
    #
    # api_key_enc is Fernet ciphertext — plaintext never leaves the
    # service. See app.core.crypto.encrypt.
    op.create_table(
        "llm_sources",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("api_key_enc", sa.Text(), nullable=True),
        sa.Column("base_url", sa.String(length=500), nullable=True),
        sa.Column("default_model", sa.String(length=100), nullable=True),
        sa.Column("weight", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        # Health tracking — written by app.llm.router.SourceSelector.
        sa.Column("success_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("circuit_open_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_llm_sources_name"),
        sa.CheckConstraint(
            "provider IN ('openai','anthropic')",
            name="ck_llm_sources_provider",
        ),
        sa.CheckConstraint(
            "weight >= 1 AND weight <= 100",
            name="ck_llm_sources_weight_range",
        ),
    )
    # The hot-path query: "give me enabled sources for provider X whose
    # circuit is closed". A composite index on (provider, enabled) keeps
    # that sub-millisecond as the table grows.
    op.create_index(
        op.f("ix_llm_sources_provider_enabled"),
        "llm_sources",
        ["provider", "enabled"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_llm_sources_provider_enabled"), table_name="llm_sources")
    op.drop_table("llm_sources")