"""AgentView — uniform projection over ``AgentTemplate`` and ``WidgetAgent``.

The chat jlmlh (``app.agents.chat_agent.run_chat_turn``) used to read
fields directly off ``AgentTemplate``. Adding a second agent flavor for
the embeddable widget meant the jlmlh would have to branch on which
model it's reading; instead we project both flavors into the same
``AgentView`` dataclass and let the jlmlh consume one shape.

Two factories:

- ``build_template_view(template)`` — sync, since ``AgentTemplate``'s
  m2m has no per-link toggle (``enabled`` lives on the source row).
- ``build_widget_agent_view(wa, session)`` — async, since
  ``WidgetAgent``'s m2m has a per-link ``enabled`` flag in the join
  table (``widget_agent_mcp_servers``); we filter to enabled rows at
  projection time so the jlmlh only sees servers it should load.

``mcp_server_ids`` is intentionally a UUID list (not
``list[McpServer]``): the jlmlh hands it to ``load_agent_mcp_tools``,
which does its own SELECT with ``.in_()`` and can leverage cache
keys derived from the ID set. Decoupling here also lets us swap
the loader implementation without rewiring the view.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy import select

from app.models.widget_agent import widget_agent_mcp_servers

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.agent_template import AgentTemplate
    from app.models.knowledge_base import KnowledgeBase
    from app.models.llm_source import LlmSource
    from app.models.widget_agent import WidgetAgent


@dataclass(frozen=True)
class AgentView:
    id: UUID
    kind: Literal["template", "widget_agent"]
    enabled: bool
    system_prompt: str | None
    model: str | None
    knowledge_base: "KnowledgeBase | None"
    llm_sources: list["LlmSource"] = field(default_factory=list)
    mcp_server_ids: list[UUID] = field(default_factory=list)


def build_template_view(template: "AgentTemplate | None") -> AgentView:
    """Sync projection of ``AgentTemplate`` → ``AgentView``.

    The template's m2m has no per-link enabled flag, so ``mcp_servers``
    is taken as-is. ``None`` template projects to a disabled default
    view with no prompt / sources / servers — the jlmlh's existing
    fallback (``load_prompt('chat_default')``) handles this.
    """
    if template is None:
        return AgentView(
            id=UUID("00000000-0000-0000-0000-000000000000"),
            kind="template",
            enabled=False,
            system_prompt=None,
            model=None,
            knowledge_base=None,
        )
    return AgentView(
        id=template.id,
        kind="template",
        enabled=template.enabled,
        system_prompt=template.system_prompt,
        model=template.model,
        knowledge_base=template.knowledge_base,
        llm_sources=list(template.llm_sources),
        mcp_server_ids=[m.id for m in template.mcp_servers],
    )


async def build_widget_agent_view(
    wa: "WidgetAgent", session: "AsyncSession",
) -> AgentView:
    """Async projection of ``WidgetAgent`` → ``AgentView``.

    Filters ``widget_agent_mcp_servers`` to enabled links because the
    jlmlh must not load tools that admin explicitly disabled for this
    specific widget. Other fields are taken as-is from the eager-loaded
    relationships (``knowledge_base`` joined, ``llm_sources`` selectin).
    """
    rows = await session.execute(
        select(widget_agent_mcp_servers.c.mcp_server_id).where(
            widget_agent_mcp_servers.c.widget_agent_id == wa.id,
            widget_agent_mcp_servers.c.enabled.is_(True),
        )
    )
    enabled_ids = [r[0] for r in rows.all()]
    return AgentView(
        id=wa.id,
        kind="widget_agent",
        enabled=wa.enabled,
        system_prompt=wa.system_prompt,
        model=wa.model,
        knowledge_base=wa.knowledge_base,
        llm_sources=list(wa.llm_sources),
        mcp_server_ids=enabled_ids,
    )