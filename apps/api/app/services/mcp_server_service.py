# app/services/mcp_server_service.py
"""CRUD on McpServer rows. Plaintext env values come from the API and
are encrypted with Fernet before they hit the DB."""
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import encrypt
from app.models.mcp_server import McpServer
from app.schemas.admin import McpServerCreate, McpServerEnvVar, McpServerUpdate


class McpServerNotFound(Exception):
    pass


class McpServerNameTaken(Exception):
    pass


def _pack_env(env: list[McpServerEnvVar] | None) -> list[dict[str, str]] | None:
    """Encrypt each env value; return the storage shape (list of dicts)."""
    if env is None:
        return None
    return [{"name": e.name, "value_enc": encrypt(e.value) or ""} for e in env]


def _unpack_env(env_enc: list[dict[str, str]] | None) -> list[str]:
    """For the API response we only expose env names, never values."""
    return [e["name"] for e in (env_enc or [])]


class McpServerService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def list_all(self) -> list[McpServer]:
        result = await self._s.scalars(
            select(McpServer).order_by(McpServer.created_at.desc())
        )
        return list(result)

    async def get(self, server_id: UUID | str) -> McpServer:
        sid = server_id if isinstance(server_id, UUID) else UUID(str(server_id))
        s = await self._s.get(McpServer, sid)
        if s is None:
            raise McpServerNotFound(str(sid))
        return s

    async def create(self, body: McpServerCreate) -> McpServer:
        existing = await self._s.scalar(
            select(McpServer).where(McpServer.name == body.name)
        )
        if existing is not None:
            raise McpServerNameTaken(body.name)
        s = McpServer(
            name=body.name,
            description=body.description,
            transport=body.transport,
            command=body.command,
            args=body.args,
            env_enc=_pack_env(body.env),
            url=body.url,
            headers=body.headers,
            enabled=body.enabled,
        )
        self._s.add(s)
        await self._s.commit()
        await self._s.refresh(s)
        # New server may already be attached to a template by another path.
        from app.mcp.loader import clear_agent_cache
        clear_agent_cache()
        return s

    async def update(self, server_id: UUID | str, body: McpServerUpdate) -> McpServer:
        s = await self.get(server_id)
        # Whitelist mutable fields (don't allow id/created_at/updated_at)
        for field in ("name", "description", "transport", "command", "args",
                      "url", "headers", "enabled"):
            value = getattr(body, field)
            if value is not None:
                setattr(s, field, value)
        if body.env is not None:
            s.env_enc = _pack_env(body.env)
        await self._s.commit()
        await self._s.refresh(s)
        # Invalidate ALL agent caches: this server may be attached to
        # several templates/widgets and toggling enabled must take
        # effect immediately on the next chat. The legacy
        # ``clear_template_cache`` symbol was removed when the loader
        # switched to ``clear_agent_cache``; a no-arg call drops the
        # whole cache, which matches the prior semantics.
        from app.mcp.loader import clear_agent_cache
        clear_agent_cache()
        return s

    async def delete(self, server_id: UUID | str) -> None:
        s = await self.get(server_id)
        await self._s.delete(s)
        await self._s.commit()
        from app.mcp.loader import clear_agent_cache
        clear_agent_cache()
