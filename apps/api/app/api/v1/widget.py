# app/api/v1/widget.py
"""Public widget-facing endpoints.

Auth: ``X-Widget-Token`` + ``X-Visitor-Id`` headers (see
``app.api.deps_widget.get_widget_identity``). There is no JWT, no
user table, no signup — these endpoints accept only what's in the
two headers.

SSE: ``stream_reply`` writes events with the same shape as the
``/api/v1/conversations/{id}/messages`` endpoint (delta / step /
tool_call / tool_result / done). The widget bundle ports the
``streamChat`` SSE parser from ``apps/web/lib/api/chat.ts`` so the
two endpoints are interchangeable on the wire.
"""
from __future__ import annotations

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps_widget import get_widget_identity
from app.core.db import get_session
from app.core.rate_limit import _chat_ip_dep, _chat_widget_dep
from app.models.widget_message import WidgetMessage
from app.models.widget_session import WidgetSession
from app.models.widget_token import WidgetToken
from app.schemas.widget import (
    WidgetMessageOut,
    WidgetSessionCreate,
    WidgetSessionOut,
)
from app.services.widget_chat_service import WidgetChatService
from app.services.widget_session_service import (
    WidgetSessionNotFound, WidgetSessionService,
)
from app.services.widget_token_service import WidgetTokenService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/widget", tags=["widget"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
IdentityDep = Annotated[tuple[WidgetToken, str], Depends(get_widget_identity)]


def _session_to_out(s: WidgetSession) -> WidgetSessionOut:
    return WidgetSessionOut(
        id=str(s.id),
        widget_token_id=str(s.widget_token_id),
        visitor_id=s.visitor_id,
        title=s.title,
        is_default=s.is_default,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


def _message_to_out(m: WidgetMessage) -> WidgetMessageOut:
    return WidgetMessageOut(
        id=str(m.id),
        widget_session_id=str(m.widget_session_id),
        role=m.role,
        content=m.content,
        tool_calls=m.tool_calls,
        tool_call_id=m.tool_call_id,
        tokens_in=m.tokens_in,
        tokens_out=m.tokens_out,
        created_at=m.created_at,
    )


def _format_sse(event: dict) -> bytes:
    """Format an event dict as an SSE ``data:`` line.

    Matches ``apps/web/lib/api/chat.ts``'s expected format: a single
    ``data: <json>\\n\\n`` chunk per event. ``ensure_ascii=False`` so
    Chinese text round-trips without mojibake.
    """
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")


def _check_path_token(token_row: WidgetToken, path_token: str) -> None:
    """Guard against hand-crafted URLs: the auth header's token must
    match the token in the path. Otherwise a visitor who knew any
    token plaintext could substitute it in the URL while presenting
    their own (still-valid) header."""
    if token_row.token_plain != path_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token mismatch")


# ---------- sessions ----------

@router.post("/{token}/sessions", response_model=WidgetSessionOut)
async def get_or_create_default_session(
    token: str,
    identity: IdentityDep,
    session: SessionDep,
) -> WidgetSessionOut:
    """Return-or-create the default session for (token, visitor).

    The default session is the one the widget lands on when a visitor
    first opens the embedded chat. Subsequent ``POST /{token}/sessions/new``
    calls create non-default sessions (a "new chat" button).
    """
    token_row, visitor_id = identity
    _check_path_token(token_row, token)
    svc = WidgetSessionService(session)
    sess = await svc.get_or_create_default(
        widget_token_id=token_row.id, visitor_id=visitor_id,
    )
    return _session_to_out(sess)


@router.post(
    "/{token}/sessions/new", response_model=WidgetSessionOut, status_code=201,
)
async def create_new_session(
    token: str,
    body: WidgetSessionCreate,
    identity: IdentityDep,
    session: SessionDep,
) -> WidgetSessionOut:
    token_row, visitor_id = identity
    _check_path_token(token_row, token)
    svc = WidgetSessionService(session)
    sess = await svc.create_new(
        widget_token_id=token_row.id,
        visitor_id=visitor_id,
        title=body.title,
    )
    return _session_to_out(sess)


@router.get("/{token}/sessions", response_model=list[WidgetSessionOut])
async def list_sessions(
    token: str,
    identity: IdentityDep,
    session: SessionDep,
) -> list[WidgetSessionOut]:
    token_row, visitor_id = identity
    _check_path_token(token_row, token)
    svc = WidgetSessionService(session)
    rows = await svc.list_for_visitor(
        widget_token_id=token_row.id, visitor_id=visitor_id,
    )
    return [_session_to_out(s) for s in rows]


# ---------- messages ----------

@router.get(
    "/{token}/sessions/{session_id}/messages",
    response_model=list[WidgetMessageOut],
)
async def list_messages(
    token: str,
    session_id: str,
    identity: IdentityDep,
    session: SessionDep,
) -> list[WidgetMessageOut]:
    token_row, visitor_id = identity
    _check_path_token(token_row, token)
    svc = WidgetChatService(session)
    try:
        msgs = await svc.list_messages(
            widget_token_id=token_row.id,
            visitor_id=visitor_id,
            session_id=session_id,
        )
    except WidgetSessionNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
    return [_message_to_out(m) for m in msgs]


@router.post("/{token}/sessions/{session_id}/messages")
async def stream_message(
    token: str,
    session_id: str,
    request: Request,
    identity: IdentityDep,
    session: SessionDep,
    # P0-1 rate limit: per-widget-token bucket (600/h default — high
    # because a single token may serve many visitors on an embedded
    # page) + per-IP safety net (120/h default). See app.core.rate_limit.
    _rl_widget: None = Depends(_chat_widget_dep),
    _rl_ip: None = Depends(_chat_ip_dep),
) -> StreamingResponse:
    """Stream an assistant reply as SSE.

    The request body matches ``apps/web/lib/api/chat.ts``'s
    ``SendMessageRequest``: ``{"content": "...", "model": "..."}``.
    ``model`` is currently ignored (the widget agent's model or the
    source's default_model wins) but accepted for parity.
    """
    token_row, visitor_id = identity
    _check_path_token(token_row, token)

    body = await request.json()
    from app.schemas.chat import SendMessageRequest
    parsed = SendMessageRequest.model_validate(body)
    user_content = parsed.content

    svc = WidgetChatService(session)
    token_svc = WidgetTokenService(session)

    async def gen():
        # Best-effort token touch; failures here must not break the
        # visitor's stream.
        try:
            await token_svc.touch(token_row.id)
        except Exception:
            logger.exception("failed to touch widget token")
        try:
            async for ev in svc.stream_reply(
                widget_token_id=token_row.id,
                visitor_id=visitor_id,
                session_id=session_id,
                user_content=user_content,
            ):
                yield _format_sse(ev)
        except WidgetSessionNotFound:
            yield _format_sse({
                "type": "error", "code": "session_not_found",
                "message": "session not found",
            })

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable nginx buffering
        },
    )