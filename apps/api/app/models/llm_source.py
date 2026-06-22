"""LLM source — one row per upstream provider+credential the agent may use.

The chat pipeline picks one source per request via weighted random selection
(see `app.llm.router.SourceSelector`), with runtime retry switching to the
next source on transient errors and a circuit breaker that opens after N
consecutive failures.

`api_key_enc` is Fernet ciphertext (`app.core.crypto.encrypt`). The API
response only exposes `has_api_key` so plaintext never leaves the server.

Health columns (`success_count`, `failure_count`, `consecutive_failures`,
`last_success_at`, `last_failure_at`, `circuit_open_until`, `last_error`)
are written by the router after each call. They drive both the circuit
breaker (consecutive_failures >= 5 → open 60s) and the success-rate
weighting that down-weights persistently failing sources.
"""
from datetime import datetime
from sqlalchemy import (
    Boolean, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer,
    String, Table, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPkMixin


# Many-to-many: which agent templates is this LLM source attached to?
# When an agent template has N sources attached, its per-turn sticky
# distribution happens only across those N (subset isolation — admin
# can carve up the global pool per agent). Empty attach list = global
# pool (all enabled sources for the provider).
agent_template_llm_sources = Table(
    "agent_template_llm_sources",
    Base.metadata,
    Column(
        "agent_template_id",
        UUID(as_uuid=True),
        ForeignKey("agent_templates.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "llm_source_id",
        UUID(as_uuid=True),
        ForeignKey("llm_sources.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class LlmSource(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "llm_sources"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 'openai' or 'anthropic' today. CheckConstraint keeps it tidy; new
    # providers require a migration.
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    # Fernet ciphertext (base64). Null means "no key set" — the source
    # will fail authentication, useful for testing the failure path.
    api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional override (e.g. self-hosted gateway, Azure-compat endpoint).
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Optional default model. Null → provider's env default kicks in.
    default_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Static weight for load balancing (1..100). Higher = more traffic.
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # --- health tracking (written by LLMRouter) ---
    success_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    last_failure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # While this is in the future, SourceSelector.pick skips the row.
    circuit_open_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("name", name="uq_llm_sources_name"),
        CheckConstraint(
            "provider IN ('openai','anthropic')",
            name="ck_llm_sources_provider",
        ),
        CheckConstraint(
            "weight >= 1 AND weight <= 100",
            name="ck_llm_sources_weight_range",
        ),
        Index("ix_llm_sources_provider_enabled", "provider", "enabled"),
    )