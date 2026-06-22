"""Pydantic schemas for the public widget endpoints.

These schemas are intentionally separate from ``app.schemas.admin``:
the admin schemas expose plaintext tokens and rich config, while
the widget schemas only describe what visitors can see and send
(session id, message content, role).
"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class WidgetSessionOut(BaseModel):
    id: str
    widget_token_id: str
    visitor_id: str
    title: str
    is_default: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WidgetSessionCreate(BaseModel):
    """Body for ``POST /{token}/sessions/new``.

    ``title`` is optional — defaults to ``"新会话"`` server-side.
    """
    title: str | None = Field(default=None, max_length=200)


class WidgetMessageOut(BaseModel):
    id: str
    widget_session_id: str
    role: str
    content: str
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---- public share-link endpoints ----------------------------------------
# These mirror the embed-flow schemas but identify the session via
# (widget_agent_id, visitor_id) instead of (widget_token_id, visitor_id).


class PublicAgentOut(BaseModel):
    """Minimal agent info for the share landing page.

    No MCP/LLM/KB details leak — visitors only need to know the agent's
    name + description to render the chat header.

    ``history_enabled`` is exposed so future client logic can branch on
    it (e.g. to display a "no history" badge). The current share page
    doesn't branch — the backend transparently handles persistence.
    """
    id: str
    name: str
    description: str | None = None
    share_slug: str
    history_enabled: bool = True

    model_config = ConfigDict(from_attributes=True)


class PublicSessionOut(BaseModel):
    id: str
    widget_agent_id: str
    visitor_id: str
    title: str
    is_default: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicMessageCreate(BaseModel):
    """Body for ``POST /chat/{slug}/sessions/{sid}/messages``.

    Just the user message text — no token, no visitor id (those live in
    URL / localStorage and the server joins them via the session row).
    """
    content: str = Field(..., min_length=1, max_length=32000)


class PublicMessageOut(BaseModel):
    id: str
    widget_session_id: str
    role: str
    content: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)