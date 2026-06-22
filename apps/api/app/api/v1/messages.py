# app/api/v1/messages.py
import json
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.deps import CurrentUser
from app.core.db import get_session
from app.core.rate_limit import _chat_ip_dep, _chat_user_dep
from app.models.message import Message
from app.schemas.chat import SendMessageRequest
from app.schemas.message import MessageOut
from app.services.chat_service import ChatService
from app.services.conversation_service import ConversationNotFound

router = APIRouter(prefix="/conversations/{conversation_id}/messages", tags=["messages"])


def _to_uuid(value: str | uuid.UUID) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


@router.get("", response_model=list[MessageOut])
async def list_messages(
    conversation_id: str, user: CurrentUser,
    session: AsyncSession = Depends(get_session),
    limit: int = 100,
):
    # First, ensure the conversation belongs to the user (will 404 if not).
    from app.services.conversation_service import ConversationService
    try:
        await ConversationService(session).get_for_user(
            conversation_id=conversation_id, user_id=str(user.id)
        )
    except ConversationNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from e

    result = await session.scalars(
        select(Message)
        .where(Message.conversation_id == _to_uuid(conversation_id))
        .order_by(Message.created_at.asc())
        .limit(limit)
    )
    return list(result)


@router.post("")
async def send_message(
    conversation_id: str,
    body: SendMessageRequest,
    user: CurrentUser,
    session: AsyncSession = Depends(get_session),
    # P0-1 rate limit: per-user bucket (tight, 60/h default) + per-IP
    # safety net (looser, 120/h default). See app.core.rate_limit.
    _rl_user: None = Depends(_chat_user_dep),
    _rl_ip: None = Depends(_chat_ip_dep),
):
    # ChatService builds its own LLMRouter from the request-scoped session,
    # which picks from the admin-managed llm_sources table (with weighted
    # load balancing + retry + circuit breaker) and records success/failure
    # back to the rows. No llm_factory kwarg — that's a test seam only.
    svc = ChatService(session)

    async def event_gen():
        try:
            async for event in svc.stream_reply(
                user_id=str(user.id),
                conversation_id=conversation_id,
                user_content=body.content,
                model=body.model,
            ):
                yield {"event": event["type"], "data": json.dumps(event, ensure_ascii=False)}
        except ConversationNotFound:
            yield {"event": "error", "data": json.dumps(
                {"type": "error", "code": "not_found", "message": "conversation not found"}
            )}

    return EventSourceResponse(event_gen())
