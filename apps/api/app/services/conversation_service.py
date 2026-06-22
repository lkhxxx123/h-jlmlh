# app/services/conversation_service.py
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_template import AgentTemplate
from app.models.conversation import Conversation


class ConversationNotFound(Exception): ...
class ConversationForbidden(Exception): ...


async def resolve_default_template_id(session: AsyncSession) -> UUID | None:
    """Pick the active template deterministically (oldest enabled one).
    Returns None if no enabled templates exist — callers should fall back to
    the static default behavior in that case."""
    return await session.scalar(
        select(AgentTemplate.id)
        .where(AgentTemplate.enabled == True)  # noqa: E712
        .order_by(AgentTemplate.created_at.asc())
        .limit(1)
    )


class ConversationService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def create(
        self, *, user_id: str, title: str | None = None,
        model: str | None = None, system_prompt: str | None = None,
        agent_template_id: UUID | None = None,
    ) -> Conversation:
        # Coerce user_id to UUID for sqlite compatibility (UUID(as_uuid=True) column).
        uid = UUID(user_id) if not isinstance(user_id, UUID) else user_id
        # If the caller didn't bind a specific template, stamp the default one.
        # This makes the chat_service's per-turn template lookup O(1) — the
        # conversation row already carries the FK, so chat_service doesn't
        # need to resolve "what's active right now" every request.
        if agent_template_id is None:
            agent_template_id = await resolve_default_template_id(self._s)
        conv = Conversation(
            user_id=uid,
            title=title or "New conversation",
            model=model or "gpt-4o-mini",
            system_prompt=system_prompt,
            agent_template_id=agent_template_id,
        )
        self._s.add(conv)
        await self._s.commit()
        await self._s.refresh(conv)
        return conv

    async def list_for_user(self, *, user_id: str, limit: int = 50) -> list[Conversation]:
        uid = UUID(user_id) if not isinstance(user_id, UUID) else user_id
        result = await self._s.scalars(
            select(Conversation)
            .where(Conversation.user_id == uid)
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        )
        return list(result)

    async def get_for_user(self, *, conversation_id: str, user_id: str) -> Conversation:
        pk = UUID(conversation_id) if not isinstance(conversation_id, UUID) else conversation_id
        conv = await self._s.get(Conversation, pk)
        if conv is None:
            raise ConversationNotFound(conversation_id)
        if str(conv.user_id) != str(user_id):
            raise ConversationNotFound(conversation_id)  # don't leak existence
        return conv

    async def update(self, *, conversation_id: str, user_id: str, **fields) -> Conversation:
        conv = await self.get_for_user(conversation_id=conversation_id, user_id=user_id)
        for k, v in fields.items():
            if v is not None and hasattr(conv, k):
                setattr(conv, k, v)
        await self._s.commit()
        await self._s.refresh(conv)
        return conv

    async def delete(self, *, conversation_id: str, user_id: str) -> None:
        conv = await self.get_for_user(conversation_id=conversation_id, user_id=user_id)
        await self._s.delete(conv)
        await self._s.commit()
