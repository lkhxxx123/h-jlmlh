# app/api/v1/admin.py
"""Admin CRUD endpoints — guarded by AdminUser (= require_admin).

Four resource groups:
- /admin/mcp-servers       manage MCP server configs (stdio subprocs, SSE, http)
- /admin/knowledge-bases   manage external knowledge base API refs
- /admin/agent-templates   bundle system_prompt + model + KB + MCP servers
- /admin/llm-sources       manage upstream LLM provider credentials (one
                           row per key/source); the chat pipeline picks
                           one via weighted random with runtime retry
                           and circuit-breaker health tracking
"""
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminUser
from app.core.db import get_session
from app.schemas.admin import (
    AgentTemplateCreate, AgentTemplateOut, AgentTemplateUpdate,
    KnowledgeBaseCreate, KnowledgeBaseOut, KnowledgeBaseTestResult, KnowledgeBaseUpdate,
    LlmSourceCreate, LlmSourceOut, LlmSourceTestResult, LlmSourceUpdate,
    McpServerCreate, McpServerEnvVar, McpServerOut, McpServerTestResult, McpServerUpdate,
    RateLimitConfigOut, RateLimitConfigUpdate,
    WidgetAgentCreate, WidgetAgentOut, WidgetAgentUpdate,
    WidgetTokenCreate, WidgetTokenOut, WidgetTokenRotateOut, WidgetTokenUpdate,
)
from app.services.agent_template_service import (
    AgentTemplateNameTaken, AgentTemplateNotFound, AgentTemplateService,
)
from app.services.knowledge_base_service import (
    KnowledgeBaseNameTaken, KnowledgeBaseNotFound, KnowledgeBaseService,
)
from app.services.llm_source_service import (
    LlmSourceNameTaken, LlmSourceNotFound, LlmSourceService,
)
from app.services.mcp_server_service import (
    McpServerNameTaken, McpServerNotFound, McpServerService,
)
from app.services.rate_limit_config_service import RateLimitConfigService
from app.services.widget_agent_service import (
    WidgetAgentNameTaken, WidgetAgentNotFound, WidgetAgentService,
)
from app.services.widget_token_service import (
    WidgetTokenNameTaken, WidgetTokenNotFound, WidgetTokenService,
)


def _db(AdminUser, session: AsyncSession = Depends(get_session)) -> AsyncSession:
    return session


SessionDep = Annotated[AsyncSession, Depends(get_session)]

mcp_router = APIRouter(prefix="/mcp-servers", tags=["admin-mcp"])
kb_router = APIRouter(prefix="/knowledge-bases", tags=["admin-kb"])
template_router = APIRouter(prefix="/agent-templates", tags=["admin-templates"])
llm_router = APIRouter(prefix="/llm-sources", tags=["admin-llm"])
widget_agent_router = APIRouter(prefix="/widget-agents", tags=["admin-widget-agents"])
widget_token_router = APIRouter(prefix="/widget-tokens", tags=["admin-widget-tokens"])


# ---- MCP Servers ----

@mcp_router.get("", response_model=list[McpServerOut])
async def list_mcp_servers(_: AdminUser, session: SessionDep):
    servers = await McpServerService(session).list_all()
    # Don't expose raw env values — only names + presence
    out = []
    for s in servers:
        out.append(McpServerOut(
            id=str(s.id), name=s.name, description=s.description,
            transport=s.transport, command=s.command, args=s.args,
            env_names=[e["name"] for e in (s.env_enc or [])],
            url=s.url, headers=s.headers, enabled=s.enabled,
            health_status=s.health_status, created_at=s.created_at, updated_at=s.updated_at,
        ))
    return out


@mcp_router.post("", response_model=McpServerOut, status_code=201)
async def create_mcp_server(body: McpServerCreate, _: AdminUser, session: SessionDep):
    try:
        s = await McpServerService(session).create(body)
    except McpServerNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return McpServerOut(
        id=str(s.id), name=s.name, description=s.description,
        transport=s.transport, command=s.command, args=s.args,
        env_names=[e["name"] for e in (s.env_enc or [])],
        url=s.url, headers=s.headers, enabled=s.enabled,
        health_status=s.health_status, created_at=s.created_at, updated_at=s.updated_at,
    )


@mcp_router.patch("/{server_id}", response_model=McpServerOut)
async def update_mcp_server(server_id: UUID, body: McpServerUpdate, _: AdminUser, session: SessionDep):
    try:
        s = await McpServerService(session).update(server_id, body)
    except McpServerNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return McpServerOut(
        id=str(s.id), name=s.name, description=s.description,
        transport=s.transport, command=s.command, args=s.args,
        env_names=[e["name"] for e in (s.env_enc or [])],
        url=s.url, headers=s.headers, enabled=s.enabled,
        health_status=s.health_status, created_at=s.created_at, updated_at=s.updated_at,
    )


@mcp_router.get("/{server_id}", response_model=McpServerOut)
async def get_mcp_server(server_id: UUID, _: AdminUser, session: SessionDep):
    try:
        s = await McpServerService(session).get(server_id)
    except McpServerNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return McpServerOut(
        id=str(s.id), name=s.name, description=s.description,
        transport=s.transport, command=s.command, args=s.args,
        env_names=[e["name"] for e in (s.env_enc or [])],
        url=s.url, headers=s.headers, enabled=s.enabled,
        health_status=s.health_status, created_at=s.created_at, updated_at=s.updated_at,
    )


@mcp_router.delete("/{server_id}", status_code=204)
async def delete_mcp_server(server_id: UUID, _: AdminUser, session: SessionDep):
    try:
        await McpServerService(session).delete(server_id)
    except McpServerNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))


# ---- MCP test connection (does NOT mutate the DB) ----

import asyncio
import time

from app.core.crypto import encrypt as _encrypt


class _TmpServer:
    """Duck-typed row used by `_servers_to_config` for inline test runs."""
    def __init__(self, body: McpServerCreate):
        self.name = body.name
        self.transport = body.transport
        self.command = body.command
        self.args = body.args
        self.env_enc = [
            {"name": e.name, "value_enc": _encrypt(e.value) or ""}
            for e in (body.env or [])
        ]
        self.url = body.url
        self.headers = body.headers


async def _probe_mcp(config: dict) -> McpServerTestResult:
    """Build a MultiServerMCPClient, call get_tools(), tear down.
    Returns a McpServerTestResult regardless of success/failure."""
    if not config:
        return McpServerTestResult(ok=False, error="配置无效：缺少必要字段")
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except ImportError as e:
        return McpServerTestResult(ok=False, error=f"langchain-mcp-adapters 未安装: {e}")
    t0 = time.time()
    client = None
    try:
        client = MultiServerMCPClient(config)
        tools = await asyncio.wait_for(client.get_tools(), timeout=15.0)
        latency_ms = int((time.time() - t0) * 1000)
        return McpServerTestResult(
            ok=True,
            tool_count=len(tools),
            tool_names=[t.name for t in tools],
            latency_ms=latency_ms,
        )
    except asyncio.TimeoutError:
        latency_ms = int((time.time() - t0) * 1000)
        return McpServerTestResult(ok=False, error="连接超时（>15s）", latency_ms=latency_ms)
    except Exception as e:
        latency_ms = int((time.time() - t0) * 1000)
        return McpServerTestResult(ok=False, error=f"{type(e).__name__}: {e}", latency_ms=latency_ms)
    finally:
        # Tear down stdio subprocesses if the client exposes aclose.
        if client is not None and hasattr(client, "aclose"):
            try:
                await client.aclose()
            except Exception:
                pass


@mcp_router.post("/test-config", response_model=McpServerTestResult)
async def test_mcp_config(body: McpServerCreate, _: AdminUser):
    """Probe an MCP server config WITHOUT saving it. Used by the
    "测试连接" button in the create dialog so admins can validate
    before commit."""
    from app.mcp.loader import _servers_to_config
    config = _servers_to_config([_TmpServer(body)])
    return await _probe_mcp(config)


@mcp_router.post("/{server_id}/test", response_model=McpServerTestResult)
async def test_mcp_server(server_id: UUID, _: AdminUser, session: SessionDep):
    """Probe a saved MCP server row and update its health_status.
    Used by the "测试连接" button in the edit dialog."""
    from app.mcp.loader import _servers_to_config
    s = await McpServerService(session).get(server_id)
    config = _servers_to_config([s])
    result = await _probe_mcp(config)
    new_status = "healthy" if result.ok else "unhealthy"
    if s.health_status != new_status:
        s.health_status = new_status
        await session.commit()
    return result


# ---- Knowledge Bases ----

@kb_router.get("", response_model=list[KnowledgeBaseOut])
async def list_kbs(_: AdminUser, session: SessionDep):
    kbs = await KnowledgeBaseService(session).list_all()
    return [
        KnowledgeBaseOut(
            id=str(k.id), name=k.name, description=k.description, api_url=k.api_url,
            has_api_key=bool(k.api_key_enc), response_format=k.response_format,
            enabled=k.enabled, created_at=k.created_at, updated_at=k.updated_at,
        )
        for k in kbs
    ]


@kb_router.post("", response_model=KnowledgeBaseOut, status_code=201)
async def create_kb(body: KnowledgeBaseCreate, _: AdminUser, session: SessionDep):
    try:
        k = await KnowledgeBaseService(session).create(body)
    except KnowledgeBaseNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return KnowledgeBaseOut(
        id=str(k.id), name=k.name, description=k.description, api_url=k.api_url,
        has_api_key=bool(k.api_key_enc), response_format=k.response_format,
        enabled=k.enabled, created_at=k.created_at, updated_at=k.updated_at,
    )


@kb_router.patch("/{kb_id}", response_model=KnowledgeBaseOut)
async def update_kb(kb_id: UUID, body: KnowledgeBaseUpdate, _: AdminUser, session: SessionDep):
    try:
        k = await KnowledgeBaseService(session).update(kb_id, body)
    except KnowledgeBaseNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return KnowledgeBaseOut(
        id=str(k.id), name=k.name, description=k.description, api_url=k.api_url,
        has_api_key=bool(k.api_key_enc), response_format=k.response_format,
        enabled=k.enabled, created_at=k.created_at, updated_at=k.updated_at,
    )


@kb_router.get("/{kb_id}", response_model=KnowledgeBaseOut)
async def get_kb(kb_id: UUID, _: AdminUser, session: SessionDep):
    try:
        k = await KnowledgeBaseService(session).get(kb_id)
    except KnowledgeBaseNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return KnowledgeBaseOut(
        id=str(k.id), name=k.name, description=k.description, api_url=k.api_url,
        has_api_key=bool(k.api_key_enc), response_format=k.response_format,
        enabled=k.enabled, created_at=k.created_at, updated_at=k.updated_at,
    )


@kb_router.delete("/{kb_id}", status_code=204)
async def delete_kb(kb_id: UUID, _: AdminUser, session: SessionDep):
    try:
        await KnowledgeBaseService(session).delete(kb_id)
    except KnowledgeBaseNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))


# ---- KB test connection (does NOT mutate the DB) -----------------------

async def _probe_kb(
    *, api_url: str, api_key: str | None, timeout_s: float = 10.0,
) -> KnowledgeBaseTestResult:
    """Probe a KB endpoint with a tiny "ping" query.

    Mirrors the request shape used by the production
    `search_knowledge_base` tool: POST `{query, top_k=1}`, Bearer auth
    if `api_key` is set. We treat any 2xx + JSON as success — the
    response *shape* is the user's responsibility (they pick
    `response_format` at config time). This catches: DNS / connect /
    TLS failures (RequestError), timeouts, ≥400 (auth / 404 / 5xx),
    and HTML / non-JSON bodies (e.g. a gateway intercepting the call).

    Never raises — wraps everything in the result struct so the UI can
    show a single toast / inline message regardless of failure mode.
    """
    import httpx  # local import — optional dep, not used in the hot path

    if not api_url:
        return KnowledgeBaseTestResult(ok=False, error="api_url 未设置")

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    t0 = time.time()
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.post(
                api_url,
                json={"query": "ping", "top_k": 1},
                headers=headers,
            )
        latency_ms = int((time.time() - t0) * 1000)
        if resp.status_code >= 400:
            return KnowledgeBaseTestResult(
                ok=False,
                status_code=resp.status_code,
                latency_ms=latency_ms,
                error=f"HTTP {resp.status_code}: {resp.reason_phrase or 'error'}",
            )
        # Best-effort JSON sniff — we don't validate the shape (that's
        # `response_format`'s job at call time), but a non-JSON body
        # almost always means a wrong endpoint / proxy interception.
        try:
            resp.json()
        except Exception as e:
            return KnowledgeBaseTestResult(
                ok=False,
                status_code=resp.status_code,
                latency_ms=latency_ms,
                error=f"响应不是有效 JSON: {type(e).__name__}",
            )
        return KnowledgeBaseTestResult(
            ok=True, status_code=resp.status_code, latency_ms=latency_ms,
        )
    except asyncio.TimeoutError:
        latency_ms = int((time.time() - t0) * 1000)
        return KnowledgeBaseTestResult(
            ok=False, latency_ms=latency_ms,
            error=f"连接超时（>{timeout_s:.0f}s）",
        )
    except Exception as e:
        latency_ms = int((time.time() - t0) * 1000)
        return KnowledgeBaseTestResult(
            ok=False, latency_ms=latency_ms,
            error=f"{type(e).__name__}: {e}",
        )


@kb_router.post("/test-config", response_model=KnowledgeBaseTestResult)
async def test_kb_config(body: KnowledgeBaseCreate, _: AdminUser):
    """Probe a candidate KB WITHOUT saving it. Used by the
    "测试连接" button in the create dialog."""
    return await _probe_kb(api_url=body.api_url, api_key=body.api_key)


@kb_router.post("/{kb_id}/test", response_model=KnowledgeBaseTestResult)
async def test_kb(kb_id: UUID, _: AdminUser, session: SessionDep):
    """Probe a saved KB row. KB has no health-stats columns (unlike
    LlmSource), so the probe result is not persisted — just returned.
    Used by the "测试连接" button in the edit dialog."""
    from app.core.crypto import decrypt
    try:
        kb = await KnowledgeBaseService(session).get(kb_id)
    except KnowledgeBaseNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    api_key = decrypt(kb.api_key_enc) if kb.api_key_enc else None
    return await _probe_kb(api_url=kb.api_url, api_key=api_key)


# ---- Agent Templates ----

@template_router.get("", response_model=list[AgentTemplateOut])
async def list_templates(_: AdminUser, session: SessionDep):
    templates = await AgentTemplateService(session).list_all()
    return [
        AgentTemplateOut(
            id=str(t.id), name=t.name, description=t.description,
            system_prompt=t.system_prompt, model=t.model,
            knowledge_base_id=str(t.knowledge_base_id) if t.knowledge_base_id else None,
            enabled=t.enabled,
            llm_source_ids=[str(s.id) for s in t.llm_sources],
            mcp_server_ids=[str(s.id) for s in t.mcp_servers],
            config=t.config,
            created_at=t.created_at, updated_at=t.updated_at,
        )
        for t in templates
    ]


@template_router.post("", response_model=AgentTemplateOut, status_code=201)
async def create_template(body: AgentTemplateCreate, _: AdminUser, session: SessionDep):
    try:
        t = await AgentTemplateService(session).create(body)
    except AgentTemplateNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    # Re-fetch with eager-loaded relationships
    t = await AgentTemplateService(session).get(t.id)
    return AgentTemplateOut(
        id=str(t.id), name=t.name, description=t.description,
        system_prompt=t.system_prompt, model=t.model,
        knowledge_base_id=str(t.knowledge_base_id) if t.knowledge_base_id else None,
        enabled=t.enabled,
        llm_source_ids=[str(s.id) for s in t.llm_sources],
        mcp_server_ids=[str(s.id) for s in t.mcp_servers],
        config=t.config,
        created_at=t.created_at, updated_at=t.updated_at,
    )


@template_router.patch("/{template_id}", response_model=AgentTemplateOut)
async def update_template(template_id: UUID, body: AgentTemplateUpdate, _: AdminUser, session: SessionDep):
    try:
        await AgentTemplateService(session).update(template_id, body)
    except AgentTemplateNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    t = await AgentTemplateService(session).get(template_id)
    return AgentTemplateOut(
        id=str(t.id), name=t.name, description=t.description,
        system_prompt=t.system_prompt, model=t.model,
        knowledge_base_id=str(t.knowledge_base_id) if t.knowledge_base_id else None,
        enabled=t.enabled,
        llm_source_ids=[str(s.id) for s in t.llm_sources],
        mcp_server_ids=[str(s.id) for s in t.mcp_servers],
        config=t.config,
        created_at=t.created_at, updated_at=t.updated_at,
    )


@template_router.get("/{template_id}", response_model=AgentTemplateOut)
async def get_template(template_id: UUID, _: AdminUser, session: SessionDep):
    try:
        t = await AgentTemplateService(session).get(template_id)
    except AgentTemplateNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return AgentTemplateOut(
        id=str(t.id), name=t.name, description=t.description,
        system_prompt=t.system_prompt, model=t.model,
        knowledge_base_id=str(t.knowledge_base_id) if t.knowledge_base_id else None,
        enabled=t.enabled,
        llm_source_ids=[str(s.id) for s in t.llm_sources],
        mcp_server_ids=[str(s.id) for s in t.mcp_servers],
        config=t.config,
        created_at=t.created_at, updated_at=t.updated_at,
    )


@template_router.delete("/{template_id}", status_code=204)
async def delete_template(template_id: UUID, _: AdminUser, session: SessionDep):
    try:
        await AgentTemplateService(session).delete(template_id)
    except AgentTemplateNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))


# ---- LLM Sources ----

def _llm_to_out(src) -> LlmSourceOut:
    """Build a wire-format LlmSourceOut, stripping the encrypted api_key
    ciphertext and replacing it with a presence flag. Mirrors the
    MCP/KB contract."""
    return LlmSourceOut(
        id=str(src.id), name=src.name, provider=src.provider,
        base_url=src.base_url, default_model=src.default_model,
        weight=src.weight, enabled=src.enabled,
        has_api_key=bool(src.api_key_enc),
        success_count=src.success_count, failure_count=src.failure_count,
        consecutive_failures=src.consecutive_failures,
        last_success_at=src.last_success_at, last_failure_at=src.last_failure_at,
        circuit_open_until=src.circuit_open_until, last_error=src.last_error,
        created_at=src.created_at, updated_at=src.updated_at,
    )


@llm_router.get("", response_model=list[LlmSourceOut])
async def list_llm_sources(_: AdminUser, session: SessionDep):
    rows = await LlmSourceService(session).list_all()
    return [_llm_to_out(r) for r in rows]


@llm_router.get("/{source_id}", response_model=LlmSourceOut)
async def get_llm_source(source_id: UUID, _: AdminUser, session: SessionDep):
    try:
        src = await LlmSourceService(session).get(source_id)
    except LlmSourceNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return _llm_to_out(src)


@llm_router.post("", response_model=LlmSourceOut, status_code=201)
async def create_llm_source(body: LlmSourceCreate, _: AdminUser, session: SessionDep):
    try:
        src = await LlmSourceService(session).create(body)
    except LlmSourceNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return _llm_to_out(src)


@llm_router.patch("/{source_id}", response_model=LlmSourceOut)
async def update_llm_source(source_id: UUID, body: LlmSourceUpdate, _: AdminUser, session: SessionDep):
    try:
        src = await LlmSourceService(session).update(source_id, body)
    except LlmSourceNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return _llm_to_out(src)


@llm_router.delete("/{source_id}", status_code=204)
async def delete_llm_source(source_id: UUID, _: AdminUser, session: SessionDep):
    try:
        await LlmSourceService(session).delete(source_id)
    except LlmSourceNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))


# ---- LLM test connection (mirrors MCP pattern) ----

# Cheapest available models for the probe. The test-config endpoint picks
# based on the source's provider (and default_model if set). We pick cheap
# because admins may click this button dozens of times during setup.
_PROBE_MODEL_OPENAI = "gpt-4o-mini"
_PROBE_MODEL_ANTHROPIC = "claude-3-5-haiku-20241022"


async def _probe_llm(
    *, provider: str, api_key: str | None, base_url: str | None,
    default_model: str | None, timeout_s: float = 10.0,
) -> LlmSourceTestResult:
    """Build the appropriate chat model and call `.ainvoke([HumanMessage('ping')])`
    with a hard timeout. Returns a test-result regardless of success/failure.
    Never raises — wraps everything into the result struct."""
    from langchain_core.messages import HumanMessage
    from app.core.crypto import encrypt  # noqa: F401  (sanity import — used below)
    from app.models.llm_source import LlmSource  # noqa: F401

    if not api_key:
        return LlmSourceTestResult(ok=False, error="api_key 未设置")

    model = default_model or (
        _PROBE_MODEL_OPENAI if provider == "openai" else _PROBE_MODEL_ANTHROPIC
    )
    t0 = time.time()
    try:
        if provider == "openai":
            from langchain_openai import ChatOpenAI
            llm = ChatOpenAI(
                model=model, api_key=api_key, base_url=base_url,
                streaming=False, max_retries=0,
            )
        elif provider == "anthropic":
            from langchain_anthropic import ChatAnthropic
            llm = ChatAnthropic(
                model=model, api_key=api_key,
                base_url=base_url or "https://api.anthropic.com",
                streaming=False, max_retries=0,
            )
        else:
            return LlmSourceTestResult(ok=False, error=f"unknown provider: {provider}")
        await asyncio.wait_for(
            llm.ainvoke([HumanMessage(content="ping")]),
            timeout=timeout_s,
        )
        latency_ms = int((time.time() - t0) * 1000)
        return LlmSourceTestResult(ok=True, latency_ms=latency_ms, model_used=model)
    except asyncio.TimeoutError:
        latency_ms = int((time.time() - t0) * 1000)
        return LlmSourceTestResult(
            ok=False, latency_ms=latency_ms, model_used=model,
            error=f"连接超时（>{timeout_s:.0f}s）",
        )
    except Exception as e:
        latency_ms = int((time.time() - t0) * 1000)
        return LlmSourceTestResult(
            ok=False, latency_ms=latency_ms, model_used=model,
            error=f"{type(e).__name__}: {e}",
        )


@llm_router.post("/test-config", response_model=LlmSourceTestResult)
async def test_llm_config(body: LlmSourceCreate, _: AdminUser):
    """Probe a candidate source WITHOUT saving it. Used by the
    "测试连接" button in the create dialog."""
    return await _probe_llm(
        provider=body.provider, api_key=body.api_key,
        base_url=body.base_url, default_model=body.default_model,
    )


@llm_router.post("/{source_id}/test", response_model=LlmSourceTestResult)
async def test_llm_source(source_id: UUID, _: AdminUser, session: SessionDep):
    """Probe a saved source row and stamp last_success_at /
    last_failure_at + last_error on the row depending on outcome. Used
    by the "测试连接" button in the edit dialog."""
    from app.core.crypto import decrypt
    try:
        src = await LlmSourceService(session).get(source_id)
    except LlmSourceNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    api_key = decrypt(src.api_key_enc) if src.api_key_enc else None
    result = await _probe_llm(
        provider=src.provider, api_key=api_key,
        base_url=src.base_url, default_model=src.default_model,
    )
    now = datetime.now(timezone.utc)
    if result.ok:
        src.last_success_at = now
        src.last_error = None
        src.consecutive_failures = 0
        src.circuit_open_until = None
    else:
        src.last_failure_at = now
        # Don't increment counters here — this is a manual probe, not a
        # production call. We just record that an admin tried.
        src.last_error = (result.error or "unknown")[:1000]
    await session.commit()
    return result


# Aggregate router — all admin endpoints under one prefix.
# Note: include_router() calls live at the END of this file, after all
# sub-router endpoint definitions. Python evaluates decorators eagerly
# at import time, so registering sub-routers before their @router.get/
# @router.post decorators run would drop those endpoints on the floor.
router = APIRouter(prefix="/admin", tags=["admin"])


# Standalone "active template" endpoint (not on the CRUD sub-router).
# UI binds to this so admins see a single, globally-effective template.
# Returns 404 if no enabled template exists — UI uses that as the signal
# to nudge admin to create one.
@router.get("/active-template", response_model=AgentTemplateOut)
async def get_active_template(_: AdminUser, session: SessionDep):
    from app.services.conversation_service import resolve_default_template_id
    tid = await resolve_default_template_id(session)
    if tid is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no enabled template")
    t = await AgentTemplateService(session).get(tid)
    return AgentTemplateOut(
        id=str(t.id), name=t.name, description=t.description,
        system_prompt=t.system_prompt, model=t.model,
        knowledge_base_id=str(t.knowledge_base_id) if t.knowledge_base_id else None,
        enabled=t.enabled,
        llm_source_ids=[str(s.id) for s in t.llm_sources],
        mcp_server_ids=[str(s.id) for s in t.mcp_servers],
        config=t.config,
        created_at=t.created_at, updated_at=t.updated_at,
    )


# ---- Rate Limit Config (singleton) ----

@router.get("/rate-limit-config", response_model=RateLimitConfigOut)
async def get_rate_limit_config(_: AdminUser, session: SessionDep):
    """Read the current rate-limit caps.

    Returns the cached/DB snapshot. The `source` field tells the UI
    whether the values were loaded from the DB row or fell through to
    the env defaults (operator can use this as a hint that the
    migration hasn't run yet, or the row was deleted)."""
    from app.models.rate_limit_config import RateLimitConfig

    row = await session.get(RateLimitConfig, 1)
    if row is None:
        # Migration hasn't run, or the operator deleted the row.
        # Use env defaults — never crash the admin panel.
        from app.services.rate_limit_config_service import RateLimitSnapshot
        snap = RateLimitSnapshot.from_env()
        from datetime import datetime as _dt, timezone as _tz
        now = _dt.now(_tz.utc)
        return RateLimitConfigOut(
            enabled=snap.enabled,
            per_user_per_hour=snap.per_user_per_hour,
            per_visitor_per_hour=snap.per_visitor_per_hour,
            per_widget_token_per_hour=snap.per_widget_token_per_hour,
            per_ip_per_hour=snap.per_ip_per_hour,
            updated_at=now,
            updated_by=None,
            source="env",
        )
    return RateLimitConfigOut(
        enabled=row.enabled,
        per_user_per_hour=row.per_user_per_hour,
        per_visitor_per_hour=row.per_visitor_per_hour,
        per_widget_token_per_hour=row.per_widget_token_per_hour,
        per_ip_per_hour=row.per_ip_per_hour,
        updated_at=row.updated_at,
        updated_by=str(row.updated_by) if row.updated_by else None,
        source="db",
    )


@router.put("/rate-limit-config", response_model=RateLimitConfigOut)
async def update_rate_limit_config(
    body: RateLimitConfigUpdate, user: AdminUser, session: SessionDep,
):
    """Apply a partial update to the rate-limit caps.

    Only the fields the operator explicitly sent are touched. The
    service commits the change, invalidates the Redis cache, and
    returns the refreshed row — the next inbound chat request
    re-reads the new value via ``get_active_config()``.

    The Pydantic schema enforces ``ge=1`` on every int field, so a
    CHECK-constraint violation should not be reachable from a
    well-formed UI. If it does happen (e.g. concurrent admin
    edit), the service raises and FastAPI returns 500 — acceptable
    given the schema-level guard."""
    from app.models.rate_limit_config import RateLimitConfig
    updated = await RateLimitConfigService(session).update(
        body, updated_by=str(user.id),
    )
    # Re-fetch to surface the post-commit ``updated_at`` /
    # ``updated_by`` columns (the snapshot dataclass doesn't carry
    # them).
    row = await session.get(RateLimitConfig, 1)
    return RateLimitConfigOut(
        enabled=updated.enabled,
        per_user_per_hour=updated.per_user_per_hour,
        per_visitor_per_hour=updated.per_visitor_per_hour,
        per_widget_token_per_hour=updated.per_widget_token_per_hour,
        per_ip_per_hour=updated.per_ip_per_hour,
        updated_at=row.updated_at if row else None,
        updated_by=str(row.updated_by) if row and row.updated_by else None,
        source="db",
    )


# ---- Widget Agents ----

async def _widget_agent_to_out(a, session: AsyncSession) -> WidgetAgentOut:
    """Project a ``WidgetAgent`` row to its Out schema.

    Reads the per-link ``enabled`` flag from
    ``widget_agent_mcp_servers`` so the UI can render per-server
    toggles. Returns an empty map if the agent has no MCP servers
    attached (the UI treats that as "all enabled, but there's nothing
    to toggle").
    """
    from sqlalchemy import select

    from app.models.widget_agent import widget_agent_mcp_servers

    enabled_map: dict[str, bool] = {}
    if a.mcp_servers:
        rows = await session.execute(
            select(
                widget_agent_mcp_servers.c.mcp_server_id,
                widget_agent_mcp_servers.c.enabled,
            ).where(widget_agent_mcp_servers.c.widget_agent_id == a.id)
        )
        for sid, en in rows.all():
            enabled_map[str(sid)] = bool(en)
    return WidgetAgentOut(
        id=str(a.id), name=a.name, description=a.description,
        system_prompt=a.system_prompt, model=a.model,
        knowledge_base_id=str(a.knowledge_base_id) if a.knowledge_base_id else None,
        enabled=a.enabled,
        is_public=a.is_public,
        share_slug=a.share_slug,
        history_enabled=a.history_enabled,
        llm_source_ids=[str(s.id) for s in a.llm_sources],
        mcp_server_ids=[str(m.id) for m in a.mcp_servers],
        mcp_server_enabled=enabled_map,
        config=a.config,
        created_at=a.created_at, updated_at=a.updated_at,
    )


@widget_agent_router.get("", response_model=list[WidgetAgentOut])
async def list_widget_agents(_: AdminUser, session: SessionDep):
    agents = await WidgetAgentService(session).list_all()
    return [await _widget_agent_to_out(a, session) for a in agents]


@widget_agent_router.post("", response_model=WidgetAgentOut, status_code=201)
async def create_widget_agent(body: WidgetAgentCreate, _: AdminUser, session: SessionDep):
    try:
        a = await WidgetAgentService(session).create(body)
    except WidgetAgentNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return await _widget_agent_to_out(a, session)


@widget_agent_router.get("/{agent_id}", response_model=WidgetAgentOut)
async def get_widget_agent(agent_id: UUID, _: AdminUser, session: SessionDep):
    try:
        a = await WidgetAgentService(session).get(agent_id)
    except WidgetAgentNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    return await _widget_agent_to_out(a, session)


@widget_agent_router.patch("/{agent_id}", response_model=WidgetAgentOut)
async def update_widget_agent(
    agent_id: UUID, body: WidgetAgentUpdate, _: AdminUser, session: SessionDep,
):
    try:
        a = await WidgetAgentService(session).update(agent_id, body)
    except WidgetAgentNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    except WidgetAgentNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return await _widget_agent_to_out(a, session)


@widget_agent_router.delete("/{agent_id}", status_code=204)
async def delete_widget_agent(agent_id: UUID, _: AdminUser, session: SessionDep):
    try:
        await WidgetAgentService(session).delete(agent_id)
    except WidgetAgentNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    return None


# ---- Widget Tokens ----

def _widget_token_to_out(t) -> WidgetTokenOut:
    """Project a ``WidgetToken`` row to its Out schema.

    Per user requirement the plaintext ``token`` is always included
    on the wire so admin can copy it into the embed snippet. The
    schema field is mandatory; we set it from ``token_plain`` here.
    """
    return WidgetTokenOut(
        id=str(t.id),
        name=t.name,
        token=t.token_plain,
        site_url=t.site_url,
        widget_agent_id=str(t.widget_agent_id),
        widget_agent_name=t.widget_agent.name if t.widget_agent else None,
        enabled=t.enabled,
        created_at=t.created_at,
        updated_at=t.updated_at,
        last_used_at=t.last_used_at,
        session_count=t.session_count,
    )


@widget_token_router.get("", response_model=list[WidgetTokenOut])
async def list_widget_tokens(_: AdminUser, session: SessionDep):
    rows = await WidgetTokenService(session).list_all()
    return [_widget_token_to_out(t) for t in rows]


@widget_token_router.post("", response_model=WidgetTokenOut, status_code=201)
async def create_widget_token(body: WidgetTokenCreate, _: AdminUser, session: SessionDep):
    try:
        t = await WidgetTokenService(session).create(body)
    except WidgetTokenNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return _widget_token_to_out(t)


@widget_token_router.get("/{token_id}", response_model=WidgetTokenOut)
async def get_widget_token(token_id: UUID, _: AdminUser, session: SessionDep):
    try:
        t = await WidgetTokenService(session).get(token_id)
    except WidgetTokenNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    return _widget_token_to_out(t)


@widget_token_router.patch("/{token_id}", response_model=WidgetTokenOut)
async def update_widget_token(
    token_id: UUID, body: WidgetTokenUpdate, _: AdminUser, session: SessionDep,
):
    try:
        t = await WidgetTokenService(session).update(token_id, body)
    except WidgetTokenNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    except WidgetTokenNameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"name taken: {e}")
    return _widget_token_to_out(t)


@widget_token_router.delete("/{token_id}", status_code=204)
async def delete_widget_token(token_id: UUID, _: AdminUser, session: SessionDep):
    try:
        await WidgetTokenService(session).delete(token_id)
    except WidgetTokenNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    return None


@widget_token_router.post(
    "/{token_id}/rotate", response_model=WidgetTokenRotateOut,
)
async def rotate_widget_token(
    token_id: UUID, _: AdminUser, session: SessionDep,
):
    try:
        t = await WidgetTokenService(session).rotate(token_id)
    except WidgetTokenNotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {e}")
    return WidgetTokenRotateOut(token=t.token_plain)


# Sub-routers mounted on the aggregate router. Must come AFTER all
# endpoint definitions above — see the comment on the `router = ...`
# line for why.
router.include_router(mcp_router)
router.include_router(kb_router)
router.include_router(template_router)
router.include_router(llm_router)
router.include_router(widget_agent_router)
router.include_router(widget_token_router)


# ---- Chat Log (P0-2) ------------------------------------------------------
# Admin-facing audit endpoint: lets operators search and read every
# conversation across the 3 sources (login / public_share / widget_embed).
# Schema lives in ``app.schemas.chat_log``; service in
# ``app.services.chat_log_service``. Detail endpoint takes (source, id)
# so a UUID from one source can't silently resolve in another.

from datetime import datetime as _dt

from fastapi import Query as _Query

from app.schemas.chat_log import (
    ChatLogDetailOut,
    ChatLogListFilters,
    ChatLogListResponse,
    ChatLogSource as _ChatLogSource,
)
from app.services.chat_log_service import (
    BadId as _ChatLogBadId,
    ChatLogService,
    NotFound as _ChatLogNotFound,
)

chat_log_router = APIRouter(prefix="/chat-log", tags=["admin-chat-log"])


@chat_log_router.get(
    "/conversations", response_model=ChatLogListResponse,
)
async def list_chat_log_conversations(
    _: AdminUser,
    session: SessionDep,
    source: _ChatLogSource | None = _Query(
        None, description="Narrow to one of the 3 sources.",
    ),
    q: str | None = _Query(
        None, max_length=200,
        description="Session-level keyword (title or first user message).",
    ),
    user_email: str | None = _Query(
        None, max_length=255,
        description="Login source only — substring match on user email.",
    ),
    widget_token_id: str | None = _Query(
        None, max_length=64,
        description="Widget-embed source only — exact UUID match.",
    ),
    visitor_id: str | None = _Query(
        None, max_length=64,
        description="Public-share / widget-embed — substring on visitor id.",
    ),
    agent_name: str | None = _Query(
        None, max_length=200,
        description="Substring match on agent template / widget agent name.",
    ),
    from_dt: _dt | None = _Query(
        None, description="Inclusive lower bound on created_at (ISO-8601).",
    ),
    to_dt: _dt | None = _Query(
        None, description="Exclusive upper bound on created_at (ISO-8601).",
    ),
    limit: int = _Query(50, ge=1, le=200),
    offset: int = _Query(0, ge=0, le=100_000),
):
    filters = ChatLogListFilters(
        source=source, q=q, user_email=user_email,
        widget_token_id=widget_token_id, visitor_id=visitor_id,
        agent_name=agent_name, from_dt=from_dt, to_dt=to_dt,
        limit=limit, offset=offset,
    )
    return await ChatLogService(session).list(filters)


@chat_log_router.get(
    "/conversations/{source}/{conversation_id}",
    response_model=ChatLogDetailOut,
)
async def get_chat_log_conversation(
    source: _ChatLogSource,
    conversation_id: str,
    _: AdminUser,
    session: SessionDep,
):
    try:
        return await ChatLogService(session).detail(source, conversation_id)
    except _ChatLogNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "chat log row not found") from None
    except _ChatLogBadId as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


router.include_router(chat_log_router)
