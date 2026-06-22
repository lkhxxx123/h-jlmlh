"""Public share-link chat endpoints — ``/api/v1/public/chat/{slug}``.

These are reachable by anyone; the privacy gate is the
``WidgetAgent.is_public`` flag, not auth. A visitor hitting
``/chat/{slug}`` opens a browser session keyed by a localStorage UUID
v4 (the ``X-Visitor-Id`` header), same shape as the embed flow.

Flow:
1. ``GET /chat/{slug}/agent`` — return minimal agent metadata so the
   web client can render a header.
2. ``POST /chat/{slug}/sessions`` — get-or-create the default session
   for this (agent, visitor). Visitor id comes from ``X-Visitor-Id``.
3. ``GET /chat/{slug}/sessions/{sid}/messages`` — list history.
4. ``POST /chat/{slug}/sessions/{sid}/messages`` — stream a reply
   (SSE), same shape as the embed flow.

The widget ``enabled`` and ``is_public`` flags are re-checked at every
write so flipping either off in the admin panel immediately stops new
turns; in-flight SSE streams complete normally.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.core.rate_limit import _chat_ip_dep, _chat_visitor_dep
from app.schemas.widget import (
    PublicAgentOut, PublicMessageCreate, PublicMessageOut,
    PublicSessionOut,
)
from app.services.public_chat_service import (
    PublicChatService, WidgetAgentNotPublic,
)
from app.services.widget_session_service import WidgetSessionNotFound


router = APIRouter(prefix="/public/chat", tags=["public-chat"])

SessionDep = Depends(get_session)


def _public_service(db: AsyncSession = SessionDep) -> PublicChatService:
    return PublicChatService(db)


def _require_visitor_id(
    x_visitor_id: str | None = Header(default=None, alias="X-Visitor-Id"),
) -> str:
    """Visitor id is supplied by the browser via a localStorage UUID v4.

    The shared-types definition calls for a 36-char UUID; we accept any
    string up to 64 chars and only check basic shape — visitor identity
    is a convenience for history persistence, not a security boundary.
    """
    if not x_visitor_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Visitor-Id header is required",
        )
    v = x_visitor_id.strip()
    if not v or len(v) > 64:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Visitor-Id must be 1-64 chars",
        )
    return v


@router.get("/{slug}/agent", response_model=PublicAgentOut)
async def get_public_agent(
    slug: str,
    svc: PublicChatService = Depends(_public_service),
) -> PublicAgentOut:
    try:
        wa = await svc.get_public_agent(slug)
    except WidgetAgentNotPublic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="share link not found or no longer public",
        )
    return PublicAgentOut(
        id=str(wa.id), name=wa.name, description=wa.description,
        share_slug=wa.share_slug or "",
        history_enabled=wa.history_enabled,
    )


@router.post("/{slug}/sessions", response_model=PublicSessionOut)
async def create_or_get_default_session(
    slug: str,
    visitor_id: str = Depends(_require_visitor_id),
    svc: PublicChatService = Depends(_public_service),
) -> PublicSessionOut:
    try:
        wa = await svc.get_public_agent(slug)
    except WidgetAgentNotPublic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="share link not found or no longer public",
        )
    sess = await svc._sessions.get_or_create_default_for_agent(
        widget_agent_id=wa.id, visitor_id=visitor_id,
    )
    # ``model_validate`` from an ORM row doesn't coerce UUID → str, so
    # build the response dict by hand. Same pattern as the embed flow.
    return PublicSessionOut(
        id=str(sess.id),
        widget_agent_id=str(sess.widget_agent_id),
        visitor_id=sess.visitor_id,
        title=sess.title,
        is_default=sess.is_default,
        created_at=sess.created_at,
        updated_at=sess.updated_at,
    )


@router.get(
    "/{slug}/sessions/{session_id}/messages",
    response_model=list[PublicMessageOut],
)
async def list_public_messages(
    slug: str,
    session_id: str,
    visitor_id: str = Depends(_require_visitor_id),
    svc: PublicChatService = Depends(_public_service),
) -> list[PublicMessageOut]:
    try:
        wa = await svc.get_public_agent(slug)
    except WidgetAgentNotPublic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="share link not found or no longer public",
        )
    try:
        msgs = await svc.list_messages(
            widget_agent_id=wa.id,
            visitor_id=visitor_id,
            session_id=session_id,
        )
    except WidgetSessionNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="session not found",
        )
    return [
        PublicMessageOut(
            id=str(m.id),
            widget_session_id=str(m.widget_session_id),
            role=m.role,
            content=m.content,
            tokens_in=m.tokens_in,
            tokens_out=m.tokens_out,
            created_at=m.created_at,
        )
        for m in msgs
    ]


@router.post("/{slug}/sessions/{session_id}/messages")
async def post_public_message(
    slug: str,
    session_id: str,
    body: PublicMessageCreate,
    visitor_id: str = Depends(_require_visitor_id),
    svc: PublicChatService = Depends(_public_service),
    # P0-1 rate limit: per-visitor bucket (60/h default) + per-IP safety
    # net (120/h default). See app.core.rate_limit.
    _rl_visitor: None = Depends(_chat_visitor_dep),
    _rl_ip: None = Depends(_chat_ip_dep),
) -> StreamingResponse:
    try:
        wa = await svc.get_public_agent(slug)
    except WidgetAgentNotPublic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="share link not found or no longer public",
        )

    async def event_source() -> AsyncIterator[bytes]:
        try:
            async for ev in svc.stream_reply(
                widget_agent_id=wa.id,
                visitor_id=visitor_id,
                session_id=session_id,
                user_content=body.content,
            ):
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
        except WidgetSessionNotFound:
            yield (
                f"data: {json.dumps({'type': 'error', 'code': 'session_not_found', 'message': 'session not found'}, ensure_ascii=False)}\n\n"
            ).encode("utf-8")

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )