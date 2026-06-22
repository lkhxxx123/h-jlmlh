# app/services/widget_agent_service.py
"""CRUD on ``WidgetAgent`` rows.

Mirror of ``AgentTemplateService`` — same shape, different table. The
two services don't share a base class because the m2m association
tables differ (``widget_agent_mcp_servers`` has its own ``enabled``
column per link, while ``agent_template_mcp_servers`` does too, but
they're separate tables with separate FKs so there's no clean way to
genericize the helper without contorting types).

The m2m writes are still raw SQL on the secondary table — there's no
SQLAlchemy helper for "replace the set of associated rows" that
preserves the per-link ``enabled`` flag the way we need.
"""
import re
from typing import Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.widget_agent import (
    WidgetAgent, widget_agent_llm_sources, widget_agent_mcp_servers,
)


_SLUG_RESERVED = {"new", "edit", "create", "api", "admin", "share",
                  "chat", "embed", "widget"}
_SLUG_NON_ALNUM = re.compile(r"[^a-z0-9]+")


class WidgetAgentNotFound(Exception):
    pass


class WidgetAgentNameTaken(Exception):
    pass


class WidgetAgentSlugTaken(Exception):
    pass


class WidgetAgentService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_all(self) -> list[WidgetAgent]:
        result = await self._s.scalars(
            select(WidgetAgent).order_by(WidgetAgent.created_at.desc())
        )
        return list(result)

    async def get(self, agent_id: UUID | str) -> WidgetAgent:
        aid = agent_id if isinstance(agent_id, UUID) else UUID(str(agent_id))
        a = await self._s.get(WidgetAgent, aid)
        if a is None:
            raise WidgetAgentNotFound(str(aid))
        return a

    async def get_by_slug(self, slug: str) -> WidgetAgent | None:
        """Public-share lookup: only returns rows where ``is_public`` is
        true. The slug itself isn't secret — it appears in the URL — so
        the privacy gate is the ``is_public`` flag, not the slug.
        """
        result = await self._s.scalar(
            select(WidgetAgent).where(
                WidgetAgent.share_slug == slug,
                WidgetAgent.is_public.is_(True),
            )
        )
        return result

    async def create(self, body) -> WidgetAgent:
        existing = await self._s.scalar(
            select(WidgetAgent).where(WidgetAgent.name == body.name)
        )
        if existing is not None:
            raise WidgetAgentNameTaken(body.name)
        a = WidgetAgent(
            name=body.name,
            description=body.description,
            system_prompt=body.system_prompt,
            model=body.model,
            knowledge_base_id=body.knowledge_base_id,
            enabled=body.enabled,
            is_public=getattr(body, "is_public", False) or False,
            # ``getattr`` with a default so old clients that don't send
            # the field still get the True (default-on) behavior.
            history_enabled=getattr(body, "history_enabled", True),
            config=body.config,
        )
        desired_slug = getattr(body, "share_slug", None) or _derive_slug(body.name)
        a.share_slug = await self._allocate_slug(desired_slug)
        self._s.add(a)
        await self._s.flush()
        if body.llm_source_ids:
            await self._set_llm_sources(a.id, body.llm_source_ids)
        if body.mcp_server_ids:
            # The dialog passes the per-link enabled map separately so we
            # can store it; an unset enabled_map defaults to True on all
            # links (matches the agent_template convention).
            enabled_map = getattr(body, "mcp_server_enabled", None) or {}
            await self._set_mcp_servers(a.id, body.mcp_server_ids, enabled_map)
        await self._s.commit()
        await self._s.refresh(a)
        return a

    async def update(self, agent_id: UUID | str, body) -> WidgetAgent:
        a = await self.get(agent_id)
        for field in ("name", "description", "system_prompt", "model", "enabled",
                      "is_public", "history_enabled", "config"):
            value = getattr(body, field)
            if value is not None:
                setattr(a, field, value)
        if "knowledge_base_id" in body.model_fields_set:
            a.knowledge_base_id = body.knowledge_base_id
        # Slug allocation rules:
        # 1. Admin explicitly sent ``share_slug`` as a non-null string → use
        #    that exact value (the dialog serializes the current value when
        #    unchanged, so round-trip is a no-op).
        # 2. Admin sent an empty string (``""``) → re-derive from current
        #    name. This is the "reset slug" UX path.
        # 3. Admin flipped ``is_public`` to true and no slug yet → derive
        #    from name so the agent becomes immediately accessible.
        # 4. Otherwise → leave alone.
        if "share_slug" in body.model_fields_set and body.share_slug is not None:
            desired = body.share_slug.strip() if body.share_slug.strip() else _derive_slug(a.name)
            a.share_slug = await self._allocate_slug(desired, exclude_id=a.id)
        elif getattr(body, "is_public", None) is True and not a.share_slug:
            a.share_slug = await self._allocate_slug(_derive_slug(a.name), exclude_id=a.id)
        if body.llm_source_ids is not None:
            await self._set_llm_sources(a.id, body.llm_source_ids)
        mcp_links_changed = body.mcp_server_ids is not None
        if mcp_links_changed:
            enabled_map = getattr(body, "mcp_server_enabled", None) or {}
            await self._set_mcp_servers(a.id, body.mcp_server_ids, enabled_map)
        await self._s.commit()
        await self._s.refresh(a)
        # Cache invalidation runs only after commit so we don't drop the
        # cache for a change that gets rolled back. Mirrors the template
        # service pattern — agents that share an MCP set are already
        # sharing cache entries (key is the id set, not the agent id),
        # so this is mostly a no-op today, but kept for symmetry.
        from app.mcp.loader import clear_agent_cache
        clear_agent_cache(agent_id=a.id)
        return a

    async def delete(self, agent_id: UUID | str) -> None:
        a = await self.get(agent_id)
        await self._s.delete(a)
        await self._s.commit()

    async def _set_mcp_servers(
        self,
        agent_id: UUID,
        server_ids: Sequence[UUID],
        enabled_map: dict[str, bool] | None = None,
    ) -> None:
        """Replace the widget_agent ↔ mcp_server association.

        ``enabled_map`` maps server_id (str form) → enabled bool.
        Servers not in the map default to enabled (matches
        ``agent_template_mcp_servers`` semantics where ``enabled=True``
        on insert).
        """
        await self._s.execute(
            delete(widget_agent_mcp_servers).where(
                widget_agent_mcp_servers.c.widget_agent_id == agent_id,
            )
        )
        for sid in server_ids:
            is_enabled = True if not enabled_map else bool(
                enabled_map.get(str(sid), True)
            )
            await self._s.execute(widget_agent_mcp_servers.insert().values(
                widget_agent_id=agent_id, mcp_server_id=sid, enabled=is_enabled,
            ))

    async def _set_llm_sources(
        self, agent_id: UUID, source_ids: Sequence[UUID],
    ) -> None:
        """Replace the widget_agent ↔ llm_source association.

        Empty list means "clear back to global pool" — the chat
        service treats empty attachment as global-pool behavior. The
        widget side keeps the same convention for parity.
        """
        await self._s.execute(
            delete(widget_agent_llm_sources).where(
                widget_agent_llm_sources.c.widget_agent_id == agent_id,
            )
        )
        for sid in source_ids:
            await self._s.execute(widget_agent_llm_sources.insert().values(
                widget_agent_id=agent_id, llm_source_id=sid,
            ))

    async def _allocate_slug(
        self, base: str, *, exclude_id: UUID | None = None,
    ) -> str:
        """Reserve a unique slug, falling back to ``{base}-{n}`` on collision.

        The base slug is assumed already slugified (``_derive_slug`` does
        that); we just ensure uniqueness here. We avoid reserved words so
        that e.g. ``/chat/new`` never resolves to a real agent row.
        """
        candidate = base or "agent"
        # Reserve always — public visitors hit these paths often enough
        # that "agent-{uuid_short}" reads better than a numeric suffix.
        if candidate in _SLUG_RESERVED:
            candidate = f"agent-{candidate}"
        for n in range(50):
            try_slug = candidate if n == 0 else f"{candidate}-{n}"
            existing = await self._s.scalar(
                select(WidgetAgent).where(WidgetAgent.share_slug == try_slug)
            )
            if existing is None or existing.id == exclude_id:
                return try_slug
        # Last resort: append 6-char hex of the agent id (UUID first 3 bytes).
        suffix = (exclude_id.hex if exclude_id else "")[:6] or "fallback"
        return f"{candidate}-{suffix}"


def _derive_slug(name: str) -> str:
    """Convert an agent name to a URL-safe slug.

    Lower-cases, replaces non-alphanumeric runs with single dashes, and
    trims leading/trailing dashes. Capped at 60 chars to leave room for
    collision suffixes inside the column width.
    """
    if not name:
        return "agent"
    s = _SLUG_NON_ALNUM.sub("-", name.lower()).strip("-")
    return (s or "agent")[:60]