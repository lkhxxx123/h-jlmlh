# app/services/agent_template_service.py
"""CRUD on AgentTemplate rows. The MCP server and LLM source associations
are maintained on the secondary tables via direct SQL — we don't have a
Session helper for many-to-many edits."""
from typing import Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_template import AgentTemplate
from app.models.llm_source import agent_template_llm_sources
from app.models.mcp_server import McpServer, agent_template_mcp_servers
from app.schemas.admin import AgentTemplateCreate, AgentTemplateUpdate


class AgentTemplateNotFound(Exception):
    pass


class AgentTemplateNameTaken(Exception):
    pass


class AgentTemplateService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_all(self) -> list[AgentTemplate]:
        result = await self._s.scalars(
            select(AgentTemplate).order_by(AgentTemplate.created_at.desc())
        )
        return list(result)

    async def get(self, template_id: UUID | str) -> AgentTemplate:
        tid = template_id if isinstance(template_id, UUID) else UUID(str(template_id))
        t = await self._s.get(AgentTemplate, tid)
        if t is None:
            raise AgentTemplateNotFound(str(tid))
        return t

    async def create(self, body: AgentTemplateCreate) -> AgentTemplate:
        existing = await self._s.scalar(
            select(AgentTemplate).where(AgentTemplate.name == body.name)
        )
        if existing is not None:
            raise AgentTemplateNameTaken(body.name)
        t = AgentTemplate(
            name=body.name,
            description=body.description,
            system_prompt=body.system_prompt,
            model=body.model,
            knowledge_base_id=body.knowledge_base_id,
            enabled=body.enabled,
            config=body.config,
        )
        self._s.add(t)
        await self._s.flush()  # get t.id before inserting join rows
        if body.llm_source_ids:
            await self._set_llm_sources(t.id, body.llm_source_ids)
        if body.mcp_server_ids:
            await self._set_mcp_servers(t.id, body.mcp_server_ids)
        await self._s.commit()
        await self._s.refresh(t)
        return t

    async def update(self, template_id: UUID | str, body: AgentTemplateUpdate) -> AgentTemplate:
        t = await self.get(template_id)
        for field in ("name", "description", "system_prompt", "model", "enabled", "config"):
            value = getattr(body, field)
            if value is not None:
                setattr(t, field, value)
        # knowledge_base_id = null in body means "set to null"; only update on
        # explicit value (caller sends null to clear, a UUID to set).
        if "knowledge_base_id" in body.model_fields_set:
            t.knowledge_base_id = body.knowledge_base_id
        if body.llm_source_ids is not None:
            await self._set_llm_sources(t.id, body.llm_source_ids)
        mcp_links_changed = body.mcp_server_ids is not None
        if mcp_links_changed:
            await self._set_mcp_servers(t.id, body.mcp_server_ids)
        await self._s.commit()
        await self._s.refresh(t)
        # Cache invalidation runs only after commit so we don't drop the
        # cache for a change that gets rolled back. The cache key is
        # the server-id frozenset (not the template id), so this is
        # mostly a no-op today, but kept for symmetry with the widget
        # agent path. The legacy ``clear_template_cache`` symbol was
        # removed when the loader switched to ``clear_agent_cache``.
        from app.mcp.loader import clear_agent_cache
        clear_agent_cache(agent_id=t.id)
        return t

    async def delete(self, template_id: UUID | str) -> None:
        t = await self.get(template_id)
        await self._s.delete(t)
        await self._s.commit()

    async def _set_mcp_servers(self, template_id: UUID, server_ids: Sequence[UUID]) -> None:
        """Replace the many-to-many association with exactly `server_ids`."""
        # Delete existing
        await self._s.execute(
            delete(agent_template_mcp_servers).where(
                agent_template_mcp_servers.c.agent_template_id == template_id
            )
        )
        # Insert new
        for sid in server_ids:
            await self._s.execute(agent_template_mcp_servers.insert().values(
                agent_template_id=template_id, mcp_server_id=sid, enabled=True,
            ))

    async def _set_llm_sources(self, template_id: UUID, source_ids: Sequence[UUID]) -> None:
        """Replace the many-to-many association with exactly `source_ids`.

        Empty list is a valid input — it means "clear back to global pool"
        (caller should pass [] explicitly via `is not None` to distinguish
        from "no change"). The chat_service treats empty attachment as
        global-pool behavior, so a template with no LLM sources attached
        is functionally equivalent to one with all enabled sources attached.
        """
        await self._s.execute(
            delete(agent_template_llm_sources).where(
                agent_template_llm_sources.c.agent_template_id == template_id
            )
        )
        for sid in source_ids:
            await self._s.execute(agent_template_llm_sources.insert().values(
                agent_template_id=template_id, llm_source_id=sid,
            ))
