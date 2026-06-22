# app/services/knowledge_base_service.py
"""CRUD on KnowledgeBase rows. api_key is Fernet-encrypted at rest;
the API response only exposes `has_api_key` so plaintext never leaves
the server in a GET response."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt
from app.models.knowledge_base import KnowledgeBase
from app.schemas.admin import KnowledgeBaseCreate, KnowledgeBaseUpdate


class KnowledgeBaseNotFound(Exception):
    pass


class KnowledgeBaseNameTaken(Exception):
    pass


class KnowledgeBaseService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_all(self) -> list[KnowledgeBase]:
        result = await self._s.scalars(
            select(KnowledgeBase).order_by(KnowledgeBase.created_at.desc())
        )
        return list(result)

    async def get(self, kb_id: UUID | str) -> KnowledgeBase:
        kid = kb_id if isinstance(kb_id, UUID) else UUID(str(kb_id))
        k = await self._s.get(KnowledgeBase, kid)
        if k is None:
            raise KnowledgeBaseNotFound(str(kid))
        return k

    async def create(self, body: KnowledgeBaseCreate) -> KnowledgeBase:
        existing = await self._s.scalar(
            select(KnowledgeBase).where(KnowledgeBase.name == body.name)
        )
        if existing is not None:
            raise KnowledgeBaseNameTaken(body.name)
        k = KnowledgeBase(
            name=body.name,
            description=body.description,
            api_url=body.api_url,
            api_key_enc=encrypt(body.api_key),
            response_format=body.response_format,
            enabled=body.enabled,
        )
        self._s.add(k)
        await self._s.commit()
        await self._s.refresh(k)
        return k

    async def update(self, kb_id: UUID | str, body: KnowledgeBaseUpdate) -> KnowledgeBase:
        k = await self.get(kb_id)
        for field in ("name", "description", "api_url", "response_format", "enabled"):
            value = getattr(body, field)
            if value is not None:
                setattr(k, field, value)
        # Empty string means "clear"; None means "leave alone"; non-empty means encrypt + replace
        if body.api_key is not None:
            k.api_key_enc = encrypt(body.api_key) if body.api_key else None
        await self._s.commit()
        await self._s.refresh(k)
        return k

    async def delete(self, kb_id: UUID | str) -> None:
        k = await self.get(kb_id)
        await self._s.delete(k)
        await self._s.commit()
