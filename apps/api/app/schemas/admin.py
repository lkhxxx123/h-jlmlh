# app/schemas/admin.py
"""Pydantic schemas for admin CRUD on agent templates, MCP servers,
and knowledge bases. All routes are guarded by require_admin."""
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _uuid_str(v: Any) -> str:
    return str(v) if isinstance(v, UUID) else v


# ----- Agent Templates -----

class AgentTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    system_prompt: str | None = None
    model: str | None = Field(default=None, max_length=100)
    knowledge_base_id: UUID | None = None
    enabled: bool = True
    # Empty list = global LLM pool (all enabled sources for the model
    # provider); non-empty = restrict per-turn sticky distribution to
    # exactly these sources.
    llm_source_ids: list[UUID] = Field(default_factory=list)
    mcp_server_ids: list[UUID] = Field(default_factory=list)
    config: dict[str, Any] | None = None


class AgentTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    system_prompt: str | None = None
    model: str | None = Field(default=None, max_length=100)
    knowledge_base_id: UUID | None = None
    enabled: bool | None = None
    # `is not None` distinguishes "leave alone" (missing in JSON) from
    # "clear back to global pool" ([]). Matches the mcp_server_ids contract.
    llm_source_ids: list[UUID] | None = None
    mcp_server_ids: list[UUID] | None = None
    config: dict[str, Any] | None = None


class AgentTemplateOut(BaseModel):
    id: str
    name: str
    description: str | None
    system_prompt: str | None
    model: str | None
    knowledge_base_id: str | None
    enabled: bool
    llm_source_ids: list[str]
    mcp_server_ids: list[str]
    config: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime

    @field_validator("id", "knowledge_base_id", mode="before")
    @classmethod
    def _coerce_id(cls, v: Any) -> str | None:
        return _uuid_str(v) if v is not None else None

    @field_validator("llm_source_ids", "mcp_server_ids", mode="before")
    @classmethod
    def _coerce_ids(cls, v: Any) -> list[str]:
        return [_uuid_str(x) for x in v]

    model_config = ConfigDict(from_attributes=True)


# ----- MCP Servers -----

class McpServerEnvVar(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1)  # plaintext on the wire; encrypted at rest


class McpServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    transport: str = Field(pattern=r"^(stdio|sse|http|streamable_http)$")
    command: str | None = Field(default=None, max_length=500)
    args: list[str] | None = None
    env: list[McpServerEnvVar] | None = None
    url: str | None = Field(default=None, max_length=500)
    headers: dict[str, str] | None = None
    enabled: bool = True


class McpServerUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    transport: str | None = Field(default=None, pattern=r"^(stdio|sse|http|streamable_http)$")
    command: str | None = Field(default=None, max_length=500)
    args: list[str] | None = None
    env: list[McpServerEnvVar] | None = None
    url: str | None = Field(default=None, max_length=500)
    headers: dict[str, str] | None = None
    enabled: bool | None = None


class McpServerOut(BaseModel):
    id: str
    name: str
    description: str | None
    transport: str
    command: str | None
    args: list[str] | None
    # env vars are returned WITHOUT values for safety — only names + a marker
    env_names: list[str]
    url: str | None
    headers: dict[str, str] | None
    enabled: bool
    health_status: str
    created_at: datetime
    updated_at: datetime

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v: Any) -> str:
        return _uuid_str(v)

    model_config = ConfigDict(from_attributes=True)


class McpServerTestResult(BaseModel):
    """Result of a test-connection probe against an MCP server.

    `ok=True` means we successfully called get_tools() and got ≥0 tools.
    `ok=False` means the client couldn't reach the server, the subprocess
    crashed, the protocol handshake failed, or the config was invalid.
    `latency_ms` is filled in both cases (how long we tried for)."""
    ok: bool
    tool_count: int = 0
    tool_names: list[str] = Field(default_factory=list)
    latency_ms: int = 0
    error: str | None = None


# ----- Knowledge Bases -----

class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    api_url: str = Field(min_length=1, max_length=500)
    api_key: str | None = None
    response_format: str = Field(default="auto", max_length=50)
    enabled: bool = True


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    api_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = None
    response_format: str | None = Field(default=None, max_length=50)
    enabled: bool | None = None


class KnowledgeBaseOut(BaseModel):
    id: str
    name: str
    description: str | None
    api_url: str
    # Same safety contract as MCP: we don't return the raw api_key.
    has_api_key: bool
    response_format: str
    enabled: bool
    created_at: datetime
    updated_at: datetime

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v: Any) -> str:
        return _uuid_str(v)

    model_config = ConfigDict(from_attributes=True)


# ----- LLM Sources -----

class LlmSourceCreate(BaseModel):
    """Create body for a new LLM source. `api_key` is plaintext on the
    wire — encrypted at rest via Fernet before insertion."""
    name: str = Field(min_length=1, max_length=100)
    provider: str = Field(pattern=r"^(openai|anthropic)$")
    api_key: str | None = None
    base_url: str | None = Field(default=None, max_length=500)
    default_model: str | None = Field(default=None, max_length=100)
    weight: int = Field(default=1, ge=1, le=100)
    enabled: bool = True


class LlmSourceUpdate(BaseModel):
    """Patch body. All fields optional. `api_key` uses the triple-state
    contract: None = leave alone, "" = clear, non-empty = replace.
    `reset_health` zeros success/failure/consecutive counters and clears
    the circuit breaker."""
    name: str | None = Field(default=None, max_length=100)
    provider: str | None = Field(default=None, pattern=r"^(openai|anthropic)$")
    api_key: str | None = None
    base_url: str | None = Field(default=None, max_length=500)
    default_model: str | None = Field(default=None, max_length=100)
    weight: int | None = Field(default=None, ge=1, le=100)
    enabled: bool | None = None
    reset_health: bool | None = None


class LlmSourceOut(BaseModel):
    id: str
    name: str
    provider: str
    base_url: str | None
    default_model: str | None
    weight: int
    enabled: bool
    # api_key is NEVER returned — only a presence flag.
    has_api_key: bool
    # Health stats (read-only, written by the router).
    success_count: int
    failure_count: int
    consecutive_failures: int
    last_success_at: datetime | None
    last_failure_at: datetime | None
    circuit_open_until: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @field_validator("id", mode="before")
    @classmethod
    def _coerce_id(cls, v: Any) -> str:
        return _uuid_str(v)

    model_config = ConfigDict(from_attributes=True)


class LlmSourceTestResult(BaseModel):
    """Result of a test-connection probe against an LLM source.

    `ok=True` means we successfully called `.ainvoke([HumanMessage('ping')])`
    and got a response back. `ok=False` means the key was rejected, the
    model is unavailable, or the call timed out. `latency_ms` is filled
    in both cases. `model_used` echoes which model we actually probed
    with (the source's `default_model`, or the provider's cheapest
    default if none is set)."""
    ok: bool
    latency_ms: int = 0
    model_used: str | None = None
    error: str | None = None


class KnowledgeBaseTestResult(BaseModel):
    """Result of a test-connection probe against a knowledge base endpoint.

    Mirrors the contract used by `McpServerTestResult` / `LlmSourceTestResult`:
    `ok=True` means the endpoint returned a 2xx response (we don't validate
    the response shape — that's `response_format`'s job at call time).
    `ok=False` covers timeouts, network errors, ≥400 status, and non-JSON
    bodies. `status_code` echoes the HTTP status (or 0 for transport-level
    failures). `latency_ms` is filled in both cases."""
    ok: bool
    status_code: int = 0
    latency_ms: int = 0
    error: str | None = None


# ----- Widget Agents -----

class WidgetAgentCreate(BaseModel):
    """Mirror of ``AgentTemplateCreate`` — same shape, different table.

    ``mcp_server_enabled`` is the per-link enabled map keyed by
    server id (str form); missing keys default to ``True`` on insert.
    The dialog sends the map so the admin can attach a server but
    flip it off for one specific widget without removing the link.

    ``is_public`` opts the agent into the share-link program — anyone
    hitting ``/chat/{share_slug}`` can chat anonymously. ``share_slug``
    is optional; the service auto-derives from ``name`` if blank.

    ``history_enabled`` (default True) controls whether visitor
    messages are persisted and prior history is loaded for the LLM.
    Admin can flip to False for ephemeral deployments where no
    conversation record is kept server-side.
    """
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    system_prompt: str | None = None
    model: str | None = Field(default=None, max_length=100)
    knowledge_base_id: UUID | None = None
    enabled: bool = True
    is_public: bool = False
    share_slug: str | None = Field(default=None, max_length=60)
    history_enabled: bool = True
    llm_source_ids: list[UUID] = Field(default_factory=list)
    mcp_server_ids: list[UUID] = Field(default_factory=list)
    mcp_server_enabled: dict[str, bool] | None = None
    config: dict[str, Any] | None = None


class WidgetAgentUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None
    system_prompt: str | None = None
    model: str | None = Field(default=None, max_length=100)
    knowledge_base_id: UUID | None = None
    enabled: bool | None = None
    is_public: bool | None = None
    # ``model_fields_set`` distinguishes "field omitted → leave alone"
    # from "explicitly blanked → re-derive from name". Empty string
    # in the JSON body also re-derives.
    share_slug: str | None = Field(default=None, max_length=60)
    history_enabled: bool | None = None
    llm_source_ids: list[UUID] | None = None
    mcp_server_ids: list[UUID] | None = None
    mcp_server_enabled: dict[str, bool] | None = None
    config: dict[str, Any] | None = None


class WidgetAgentOut(BaseModel):
    id: str
    name: str
    description: str | None
    system_prompt: str | None
    model: str | None
    knowledge_base_id: str | None
    enabled: bool
    is_public: bool
    share_slug: str | None
    history_enabled: bool
    llm_source_ids: list[str]
    mcp_server_ids: list[str]
    # Per-link enabled map for the MCP attach. Computed at serialization
    # time (not stored as a column on the row itself) — useful in the UI
    # so admin can toggle each server individually.
    mcp_server_enabled: dict[str, bool] = Field(default_factory=dict)
    config: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime

    @field_validator("id", "knowledge_base_id", mode="before")
    @classmethod
    def _coerce_id(cls, v: Any) -> str | None:
        return _uuid_str(v) if v is not None else None

    @field_validator("llm_source_ids", "mcp_server_ids", mode="before")
    @classmethod
    def _coerce_ids(cls, v: Any) -> list[str]:
        return [_uuid_str(x) for x in v]

    model_config = ConfigDict(from_attributes=True)


# ----- Widget Tokens -----

class WidgetTokenCreate(BaseModel):
    """Token creation body. ``widget_agent_id`` is the link — there's
    no notion of an unlinked token because every token must serve some
    agent config."""
    name: str = Field(min_length=1, max_length=100)
    site_url: str | None = Field(default=None, max_length=500)
    widget_agent_id: UUID
    enabled: bool = True


class WidgetTokenUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    site_url: str | None = Field(default=None, max_length=500)
    widget_agent_id: UUID | None = None
    enabled: bool | None = None


class WidgetTokenOut(BaseModel):
    """Token Out schema. Per user request the plaintext ``token`` is
    ALWAYS returned on list/get — admin needs to copy it into the
    ``<script>`` snippet on the third-party site. The wire
    representation is therefore plaintext at the admin boundary only;
    visitors never see this schema (they present the plaintext via
    ``X-Widget-Token`` header)."""
    id: str
    name: str
    token: str
    site_url: str | None
    widget_agent_id: str
    widget_agent_name: str | None = None  # populated by the route layer
    enabled: bool
    created_at: datetime
    updated_at: datetime
    last_used_at: datetime | None = None
    session_count: int = 0

    @field_validator("id", "widget_agent_id", mode="before")
    @classmethod
    def _coerce_id(cls, v: Any) -> str:
        return _uuid_str(v)

    model_config = ConfigDict(from_attributes=True)


class WidgetTokenRotateOut(BaseModel):
    """Response for the rotate endpoint — only the new plaintext is
    returned. The rest of the row is unchanged."""
    token: str


# ----- Rate Limit Config (admin singleton, P0-1) -----


class RateLimitConfigOut(BaseModel):
    """Read-side projection of the rate_limit_config singleton row.

    ``source`` lets the UI tell the operator where the current value
    came from — ``"db"`` when the row was edited, ``"env"`` when the
    seed row still mirrors the env defaults. After the first admin
    edit, it's always ``"db"``."""
    enabled: bool
    per_user_per_hour: int
    per_visitor_per_hour: int
    per_widget_token_per_hour: int
    per_ip_per_hour: int
    updated_at: datetime
    updated_by: str | None = None
    source: str = "db"

    model_config = ConfigDict(from_attributes=True)


class RateLimitConfigUpdate(BaseModel):
    """Write-side payload. All fields optional; the service layer
    PATCHes only the ones the operator sent. The DB-level CHECK
    constraints guarantee the integers are >= 1, so we don't repeat
    that here."""
    enabled: bool | None = None
    per_user_per_hour: int | None = Field(default=None, ge=1)
    per_visitor_per_hour: int | None = Field(default=None, ge=1)
    per_widget_token_per_hour: int | None = Field(default=None, ge=1)
    per_ip_per_hour: int | None = Field(default=None, ge=1)
