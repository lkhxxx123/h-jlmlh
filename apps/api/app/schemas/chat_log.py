"""Pydantic schemas for the admin chat-log endpoints (P0-2).

The chat log surfaces conversations from 3 backend sources, each with
its own (session, message) tables:

- ``login``           → ``conversations`` + ``messages``
- ``public_share``    → ``widget_sessions`` (widget_agent_id set) + ``widget_messages``
- ``widget_embed``    → ``widget_sessions`` (widget_token_id set) + ``widget_messages``

``/chat/{slug}`` and ``/share/{slug}`` are both front-end aliases for
``/public/chat/{slug}``; from the data model they are the same source.

Schemas intentionally do NOT include sensitive fields (passwords,
API keys, encryption material, visitor device fingerprints). The
keyword search returns only session-level hits — matched content
itself is not surfaced, to keep the PII blast radius small.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.message import MessageOut


class ChatLogSource(str, Enum):
    """Three backend sources surfaced through /admin/chat-log.

    The enum values are the URL path segment used by the detail
    endpoint (``/admin/chat-log/conversations/{source}/{id}``) so keep
    them stable — they are part of the admin UI's link surface.
    """
    login = "login"
    public_share = "public_share"
    widget_embed = "widget_embed"


# ---- list response --------------------------------------------------------


class ChatLogConversationOut(BaseModel):
    """One row in the chat-log list view.

    Identity is the (source, conversation_id) tuple — IDs are only
    unique within their source. The detail endpoint takes both to
    avoid accidental cross-source lookups (a UUID from one table
    would otherwise silently resolve in another).
    """
    id: str
    source: ChatLogSource
    title: str
    # Identity of the actor. Shape varies by source:
    # - login:        user email (e.g. "alice@example.com")
    # - public_share: visitor_id short prefix + agent name
    # - widget_embed: visitor_id short prefix + token name
    # Free-form string so the front-end can render a uniform label.
    actor_label: str
    # Agent name (login → template name, public_share → widget_agent
    # name, widget_embed → the widget_agent attached to the token).
    agent_name: str | None
    # Last user or assistant message content, truncated to ≤ 80 chars.
    last_message_preview: str | None
    # Total messages in this session (denormalized at list time to
    # avoid a second round-trip per row).
    message_count: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatLogListResponse(BaseModel):
    """Paginated list response.

    ``total`` is the unfiltered-by-pagination count after the same
    filters (excluding limit/offset). The front-end uses it to render
    a "X / total" indicator and a "next page" affordance.
    """
    items: list[ChatLogConversationOut]
    total: int
    limit: int
    offset: int


# ---- list query ------------------------------------------------------------


class ChatLogListFilters(BaseModel):
    """Validated query parameters for the list endpoint.

    Defined as a Pydantic model so FastAPI auto-validates and
    surfaces clean 422s for bad input. All fields optional so the
    endpoint behaves like a "show me everything" when called without
    any filters.
    """
    source: ChatLogSource | None = None
    # ``q`` is session-level keyword match (ILIKE on title or first
    # user message). Empty string is treated as "no filter" by the
    # service layer — we don't 422 on it because a browser may submit
    # `q=` for "search box cleared".
    q: str | None = Field(default=None, max_length=200)
    # For login source — filter by user email substring.
    user_email: str | None = Field(default=None, max_length=255)
    # For widget_embed — filter by widget_token_id (UUID).
    widget_token_id: str | None = Field(default=None, max_length=64)
    # For public_share / widget_embed — filter by visitor_id.
    visitor_id: str | None = Field(default=None, max_length=64)
    # Agent name substring (template / widget_agent).
    agent_name: str | None = Field(default=None, max_length=200)
    # ISO-8601 datetimes, inclusive lower / exclusive upper.
    from_dt: datetime | None = None
    to_dt: datetime | None = None
    # Hard caps enforced server-side; client sends what they want.
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=100_000)


# ---- detail response -------------------------------------------------------


class ChatLogDetailOut(BaseModel):
    """Detail view — conversation metadata + full message thread.

    Reuses ``MessageOut`` so the shape matches the chat page's
    message bubble props. Sources without ``tool_calls`` (e.g. the
    public share ``PublicMessageOut`` variant) pass through as None.
    """
    id: str
    source: ChatLogSource
    title: str
    actor_label: str
    agent_name: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut]
