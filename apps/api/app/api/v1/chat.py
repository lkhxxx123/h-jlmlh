# app/api/v1/chat.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.db import get_session
from app.schemas.chat import ConversationCreate, ConversationOut, ConversationUpdate
from app.services.conversation_service import (
    ConversationService, ConversationNotFound,
)

router = APIRouter(prefix="/conversations", tags=["chat"])


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    user: CurrentUser, session: AsyncSession = Depends(get_session),
):
    return await ConversationService(session).list_for_user(user_id=str(user.id))


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(
    body: ConversationCreate,
    user: CurrentUser,
    session: AsyncSession = Depends(get_session),
):
    return await ConversationService(session).create(
        user_id=str(user.id),
        title=body.title, model=body.model, system_prompt=body.system_prompt,
        agent_template_id=body.agent_template_id,
    )


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: str, user: CurrentUser,
    session: AsyncSession = Depends(get_session),
):
    try:
        return await ConversationService(session).get_for_user(
            conversation_id=conversation_id, user_id=str(user.id)
        )
    except ConversationNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found") from e


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def update_conversation(
    conversation_id: str,
    body: ConversationUpdate,
    user: CurrentUser,
    session: AsyncSession = Depends(get_session),
):
    try:
        return await ConversationService(session).update(
            conversation_id=conversation_id, user_id=str(user.id),
            title=body.title, model=body.model, system_prompt=body.system_prompt,
        )
    except ConversationNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found") from e


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str, user: CurrentUser,
    session: AsyncSession = Depends(get_session),
):
    try:
        await ConversationService(session).delete(
            conversation_id=conversation_id, user_id=str(user.id)
        )
    except ConversationNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found") from e
