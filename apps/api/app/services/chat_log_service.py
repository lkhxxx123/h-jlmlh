"""Admin chat-log service — unified query across 3 conversation sources.

Each source has its own (session, message) tables (see ``chat_log.py``
docstring for the mapping). This service composes per-source queries
into a single list / count / detail API.

Design choices:

1. **Per-source query, not SQL UNION ALL.** A ``UNION ALL`` across the
   3 (session, message) pairs is technically possible but makes the
   keyword filter (`q`) and pagination awkward — each source has
   different join columns and "agent name" comes from a different
   table. Per-source queries then merged in Python keep each branch
   legible and let us return consistent shapes via Pydantic.

2. **Pagination is per-source then merged.** With 3 sources, doing
   `LIMIT/OFFSET` on the union and ordering the merged result
   requires sorting in Python anyway (different `created_at`
   columns). We fetch ``limit`` rows from each source, merge by
   `updated_at DESC`, take the top ``limit``. For production data
   volumes (low thousands per source) this is fine; switch to a
   proper UNION + window function if it ever isn't.

3. **Keyword filter is session-level.** ``q`` matches on
   `conversations.title` OR first user message content per session.
   Matched content itself is never returned in the list payload —
   the admin clicks through to detail to see the message body. This
   keeps the PII blast radius of a list-page screenshot small.

4. **Last-message preview is denormalized at list time.** A
   correlated subquery per row would be O(N²). One separate
   per-source "last message" query batches all session IDs into a
   single `WHERE session_id IN (...) ORDER BY created_at DESC`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_template import AgentTemplate
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
from app.models.widget_agent import WidgetAgent
from app.models.widget_message import WidgetMessage
from app.models.widget_session import WidgetSession
from app.models.widget_token import WidgetToken
from app.schemas.chat_log import (
    ChatLogConversationOut,
    ChatLogDetailOut,
    ChatLogListFilters,
    ChatLogListResponse,
    ChatLogSource,
)
from app.schemas.message import MessageOut


# Cap how much preview text we pull back. Matches the schema doc
# note (≤ 80 chars in the list view).
_PREVIEW_MAX = 80


@dataclass(slots=True)
class _Row:
    """Internal shape from the per-source query before Pydantic cast.

    Holding it in a dataclass keeps the per-source branches in
    ``_list_*`` functions readable and the Pydantic construction in
    one place at the bottom.
    """
    source: ChatLogSource
    session_id: str
    title: str
    actor_label: str
    agent_name: str | None
    created_at: datetime
    updated_at: datetime


class ChatLogService:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    async def list(self, f: ChatLogListFilters) -> ChatLogListResponse:
        """Return one page of chat-log rows across all sources.

        ``source`` filter narrows to one branch; otherwise we fetch
        from each branch then merge by ``updated_at DESC``. Source
        branches that can't match a given filter (e.g. ``user_email``
        against widget sources) are skipped — passing
        ``user_email=foo`` cannot match a public_share row.
        """
        branches: list[_Branch]
        if f.source is None:
            branches = []
            if _filter_applies(f, ChatLogSource.login):
                branches.append(await self._list_login(f))
            if _filter_applies(f, ChatLogSource.public_share):
                branches.append(await self._list_public_share(f))
            if _filter_applies(f, ChatLogSource.widget_embed):
                branches.append(await self._list_widget_embed(f))
        elif f.source == ChatLogSource.login:
            branches = [await self._list_login(f)]
        elif f.source == ChatLogSource.public_share:
            branches = [await self._list_public_share(f)]
        else:
            branches = [await self._list_widget_embed(f)]

        merged = _merge_branches(branches, limit=f.limit, offset=f.offset)
        last_msgs = await self._last_messages_by_source(
            {ChatLogSource.login: [r.session_id for r in merged if r.source == ChatLogSource.login],
             ChatLogSource.public_share: [r.session_id for r in merged if r.source == ChatLogSource.public_share],
             ChatLogSource.widget_embed: [r.session_id for r in merged if r.source == ChatLogSource.widget_embed]},
        )

        items = [
            ChatLogConversationOut(
                id=r.session_id,
                source=r.source,
                title=r.title,
                actor_label=r.actor_label,
                agent_name=r.agent_name,
                last_message_preview=_preview(
                    last_msgs.get((r.source, r.session_id))
                ),
                message_count=last_msgs.count_for(r.source, r.session_id),
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in merged
        ]

        # ``total`` is per-source summed. Cheaper than re-counting
        # because the per-source queries already filtered; we just
        # drop limit/offset for the count branch.
        total = sum(await self._count_per_source(f, f.source))
        return ChatLogListResponse(
            items=items, total=total, limit=f.limit, offset=f.offset,
        )

    async def detail(
        self, source: ChatLogSource, conversation_id: str,
    ) -> ChatLogDetailOut:
        """Load one session's metadata + full message thread."""
        if source == ChatLogSource.login:
            return await self._detail_login(conversation_id)
        if source == ChatLogSource.public_share:
            return await self._detail_widget_agent(conversation_id)
        return await self._detail_widget_embed(conversation_id)

    # ------------------------------------------------------------------
    # per-source: list branches
    # ------------------------------------------------------------------

    async def _list_login(self, f: ChatLogListFilters) -> _Branch:
        """Login user conversations + first user message for ``q`` match."""
        stmt = (
            select(
                Conversation.id,
                Conversation.title,
                Conversation.created_at,
                Conversation.updated_at,
                User.email,
                User.display_name,
                AgentTemplate.name,
            )
            .join(User, User.id == Conversation.user_id)
            .outerjoin(
                AgentTemplate,
                AgentTemplate.id == Conversation.agent_template_id,
            )
        )
        conds = []
        if f.user_email:
            conds.append(User.email.ilike(f"%{f.user_email}%"))
        if f.agent_name:
            conds.append(AgentTemplate.name.ilike(f"%{f.agent_name}%"))
        if f.from_dt is not None:
            conds.append(Conversation.created_at >= f.from_dt)
        if f.to_dt is not None:
            conds.append(Conversation.created_at < f.to_dt)
        if conds:
            stmt = stmt.where(and_(*conds))

        # ``q`` keyword filter — match against title OR first user
        # message of the conversation. Subquery keeps the join
        # simple.
        if f.q:
            qsub = (
                select(Message.conversation_id)
                .where(
                    Message.conversation_id == Conversation.id,
                    Message.role == "user",
                )
                .order_by(Message.created_at.asc())
                .limit(1)
                .scalar_subquery()
            )
            first_user_content = (
                select(Message.content)
                .where(Message.id == qsub)
                .scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    Conversation.title.ilike(f"%{f.q}%"),
                    first_user_content.ilike(f"%{f.q}%"),
                )
            )

        stmt = stmt.order_by(Conversation.updated_at.desc())
        result = await self._s.execute(stmt)
        rows: list[_Row] = []
        for cid, title, created, updated, email, display, tpl in result.all():
            actor = display or email
            rows.append(_Row(
                source=ChatLogSource.login,
                session_id=str(cid),
                title=title,
                actor_label=f"{actor} <{email}>",
                agent_name=tpl,
                created_at=created,
                updated_at=updated,
            ))
        return _Branch(rows)

    async def _list_public_share(self, f: ChatLogListFilters) -> _Branch:
        """Widget agent share-link sessions (`/share/{slug}`).

        Sessions are rows in ``widget_sessions`` with
        ``widget_agent_id`` set; join to ``widget_agents`` for name
        and ``share_slug``.
        """
        stmt = (
            select(
                WidgetSession.id,
                WidgetSession.title,
                WidgetSession.visitor_id,
                WidgetSession.created_at,
                WidgetSession.updated_at,
                WidgetAgent.name,
                WidgetAgent.share_slug,
            )
            .join(WidgetAgent, WidgetAgent.id == WidgetSession.widget_agent_id)
            .where(WidgetSession.widget_agent_id.is_not(None))
        )
        conds = []
        if f.visitor_id:
            conds.append(WidgetSession.visitor_id.ilike(f"%{f.visitor_id}%"))
        if f.agent_name:
            conds.append(WidgetAgent.name.ilike(f"%{f.agent_name}%"))
        if f.from_dt is not None:
            conds.append(WidgetSession.created_at >= f.from_dt)
        if f.to_dt is not None:
            conds.append(WidgetSession.created_at < f.to_dt)
        if conds:
            stmt = stmt.where(and_(*conds))

        if f.q:
            # First user message in widget_sessions is keyed by
            # widget_session_id, not conversation_id.
            first_msg_sub = (
                select(WidgetMessage.content)
                .where(
                    WidgetMessage.widget_session_id == WidgetSession.id,
                    WidgetMessage.role == "user",
                )
                .order_by(WidgetMessage.created_at.asc())
                .limit(1)
                .scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    WidgetSession.title.ilike(f"%{f.q}%"),
                    first_msg_sub.ilike(f"%{f.q}%"),
                )
            )

        stmt = stmt.order_by(WidgetSession.updated_at.desc())
        result = await self._s.execute(stmt)
        rows = []
        for sid, title, visitor, created, updated, name, slug in result.all():
            rows.append(_Row(
                source=ChatLogSource.public_share,
                session_id=str(sid),
                title=title,
                actor_label=_visitor_label(visitor, name, slug),
                agent_name=name,
                created_at=created,
                updated_at=updated,
            ))
        return _Branch(rows)

    async def _list_widget_embed(self, f: ChatLogListFilters) -> _Branch:
        """Token-based embed sessions (`/widget/{token}`).

        Same table as public_share but with ``widget_token_id`` set
        and joined to ``widget_tokens``. The agent name comes from
        the token's attached ``widget_agent_id``.
        """
        stmt = (
            select(
                WidgetSession.id,
                WidgetSession.title,
                WidgetSession.visitor_id,
                WidgetSession.created_at,
                WidgetSession.updated_at,
                WidgetToken.name,
                WidgetAgent.name,
            )
            .join(WidgetToken, WidgetToken.id == WidgetSession.widget_token_id)
            .outerjoin(WidgetAgent, WidgetAgent.id == WidgetToken.widget_agent_id)
            .where(WidgetSession.widget_token_id.is_not(None))
        )
        conds = []
        if f.widget_token_id:
            try:
                conds.append(WidgetToken.id == UUID(str(f.widget_token_id)))
            except ValueError:
                # Garbage UUID → empty result via impossible id.
                conds.append(WidgetToken.id == UUID(int=0))
        if f.visitor_id:
            conds.append(WidgetSession.visitor_id.ilike(f"%{f.visitor_id}%"))
        if f.agent_name:
            conds.append(WidgetAgent.name.ilike(f"%{f.agent_name}%"))
        if f.from_dt is not None:
            conds.append(WidgetSession.created_at >= f.from_dt)
        if f.to_dt is not None:
            conds.append(WidgetSession.created_at < f.to_dt)
        if conds:
            stmt = stmt.where(and_(*conds))

        if f.q:
            first_msg_sub = (
                select(WidgetMessage.content)
                .where(
                    WidgetMessage.widget_session_id == WidgetSession.id,
                    WidgetMessage.role == "user",
                )
                .order_by(WidgetMessage.created_at.asc())
                .limit(1)
                .scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    WidgetSession.title.ilike(f"%{f.q}%"),
                    first_msg_sub.ilike(f"%{f.q}%"),
                )
            )

        stmt = stmt.order_by(WidgetSession.updated_at.desc())
        result = await self._s.execute(stmt)
        rows = []
        for sid, title, visitor, created, updated, tname, aname in result.all():
            rows.append(_Row(
                source=ChatLogSource.widget_embed,
                session_id=str(sid),
                title=title,
                actor_label=_visitor_label(visitor, tname, token_name=tname),
                agent_name=aname,
                created_at=created,
                updated_at=updated,
            ))
        return _Branch(rows)

    # ------------------------------------------------------------------
    # per-source: detail branches
    # ------------------------------------------------------------------

    async def _detail_login(self, conversation_id: str) -> ChatLogDetailOut:
        try:
            cid = UUID(str(conversation_id))
        except ValueError as e:
            raise _BadId("conversation_id", conversation_id) from e
        conv = await self._s.get(Conversation, cid)
        if conv is None:
            raise _NotFound()
        user = await self._s.get(User, conv.user_id)
        agent = None
        if conv.agent_template_id is not None:
            agent = await self._s.get(AgentTemplate, conv.agent_template_id)
        msgs = (await self._s.scalars(
            select(Message)
            .where(Message.conversation_id == cid)
            .order_by(Message.created_at.asc())
        )).all()
        return ChatLogDetailOut(
            id=str(conv.id),
            source=ChatLogSource.login,
            title=conv.title,
            actor_label=f"{user.display_name or user.email} <{user.email}>" if user else "?",
            agent_name=agent.name if agent else None,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            messages=[MessageOut.model_validate(m) for m in msgs],
        )

    async def _detail_widget_agent(self, session_id: str) -> ChatLogDetailOut:
        try:
            sid = UUID(str(session_id))
        except ValueError as e:
            raise _BadId("session_id", session_id) from e
        sess = await self._s.get(WidgetSession, sid)
        if sess is None or sess.widget_agent_id is None:
            raise _NotFound()
        agent = await self._s.get(WidgetAgent, sess.widget_agent_id)
        msgs = (await self._s.scalars(
            select(WidgetMessage)
            .where(WidgetMessage.widget_session_id == sid)
            .order_by(WidgetMessage.created_at.asc())
        )).all()
        return ChatLogDetailOut(
            id=str(sess.id),
            source=ChatLogSource.public_share,
            title=sess.title,
            actor_label=_visitor_label(sess.visitor_id, agent.name if agent else None, agent.share_slug if agent else None),
            agent_name=agent.name if agent else None,
            created_at=sess.created_at,
            updated_at=sess.updated_at,
            messages=[_widget_message_to_out(m) for m in msgs],
        )

    async def _detail_widget_embed(self, session_id: str) -> ChatLogDetailOut:
        try:
            sid = UUID(str(session_id))
        except ValueError as e:
            raise _BadId("session_id", session_id) from e
        sess = await self._s.get(WidgetSession, sid)
        if sess is None or sess.widget_token_id is None:
            raise _NotFound()
        token = await self._s.get(WidgetToken, sess.widget_token_id)
        agent = None
        if token is not None and token.widget_agent_id is not None:
            agent = await self._s.get(WidgetAgent, token.widget_agent_id)
        msgs = (await self._s.scalars(
            select(WidgetMessage)
            .where(WidgetMessage.widget_session_id == sid)
            .order_by(WidgetMessage.created_at.asc())
        )).all()
        return ChatLogDetailOut(
            id=str(sess.id),
            source=ChatLogSource.widget_embed,
            title=sess.title,
            actor_label=_visitor_label(sess.visitor_id, token.name if token else None, token_name=token.name if token else None),
            agent_name=agent.name if agent else None,
            created_at=sess.created_at,
            updated_at=sess.updated_at,
            messages=[_widget_message_to_out(m) for m in msgs],
        )

    # ------------------------------------------------------------------
    # helpers: counts, last messages, summary tuples
    # ------------------------------------------------------------------

    async def _count_per_source(
        self, f: ChatLogListFilters, only: ChatLogSource | None,
    ) -> list[int]:
        """Return per-source counts under the same filters.

        Returns one entry per source in the same order as ``list()``
        branches (login, public_share, widget_embed). When ``only``
        is set the others are zero — but we still sum them all for
        the total response.

        Filters that target a *specific* source (user_email → login,
        widget_token_id → widget_embed, visitor_id → widget +
        public_share) are skipped for sources they don't apply to:
        passing ``user_email=foo`` cannot match a public_share row,
        so the public_share count is 0 even though we don't apply
        the filter there.
        """
        counts = [0, 0, 0]
        if only in (None, ChatLogSource.login):
            if _filter_applies(f, ChatLogSource.login):
                counts[0] = await self._count_login(f)
        if only in (None, ChatLogSource.public_share):
            if _filter_applies(f, ChatLogSource.public_share):
                counts[1] = await self._count_public_share(f)
        if only in (None, ChatLogSource.widget_embed):
            if _filter_applies(f, ChatLogSource.widget_embed):
                counts[2] = await self._count_widget_embed(f)
        return counts

    async def _count_login(self, f: ChatLogListFilters) -> int:
        stmt = select(func.count(Conversation.id)).join(
            User, User.id == Conversation.user_id,
        ).outerjoin(
            AgentTemplate, AgentTemplate.id == Conversation.agent_template_id,
        )
        conds = []
        if f.user_email:
            conds.append(User.email.ilike(f"%{f.user_email}%"))
        if f.agent_name:
            conds.append(AgentTemplate.name.ilike(f"%{f.agent_name}%"))
        if f.from_dt is not None:
            conds.append(Conversation.created_at >= f.from_dt)
        if f.to_dt is not None:
            conds.append(Conversation.created_at < f.to_dt)
        if conds:
            stmt = stmt.where(and_(*conds))
        if f.q:
            first_msg_sub = (
                select(Message.conversation_id)
                .where(
                    Message.conversation_id == Conversation.id,
                    Message.role == "user",
                )
                .order_by(Message.created_at.asc())
                .limit(1)
                .scalar_subquery()
            )
            stmt = stmt.where(
                or_(
                    Conversation.title.ilike(f"%{f.q}%"),
                    select(Message.content)
                    .where(Message.id == first_msg_sub)
                    .scalar_subquery()
                    .ilike(f"%{f.q}%"),
                )
            )
        return int((await self._s.execute(stmt)).scalar_one())

    async def _count_public_share(self, f: ChatLogListFilters) -> int:
        stmt = (
            select(func.count(WidgetSession.id))
            .join(WidgetAgent, WidgetAgent.id == WidgetSession.widget_agent_id)
            .where(WidgetSession.widget_agent_id.is_not(None))
        )
        conds = []
        if f.visitor_id:
            conds.append(WidgetSession.visitor_id.ilike(f"%{f.visitor_id}%"))
        if f.agent_name:
            conds.append(WidgetAgent.name.ilike(f"%{f.agent_name}%"))
        if f.from_dt is not None:
            conds.append(WidgetSession.created_at >= f.from_dt)
        if f.to_dt is not None:
            conds.append(WidgetSession.created_at < f.to_dt)
        if f.q:
            first_msg_sub = (
                select(WidgetMessage.content)
                .where(
                    WidgetMessage.widget_session_id == WidgetSession.id,
                    WidgetMessage.role == "user",
                )
                .order_by(WidgetMessage.created_at.asc())
                .limit(1)
                .scalar_subquery()
            )
            conds.append(or_(
                WidgetSession.title.ilike(f"%{f.q}%"),
                first_msg_sub.ilike(f"%{f.q}%"),
            ))
        if conds:
            stmt = stmt.where(and_(*conds))
        return int((await self._s.execute(stmt)).scalar_one())

    async def _count_widget_embed(self, f: ChatLogListFilters) -> int:
        stmt = (
            select(func.count(WidgetSession.id))
            .join(WidgetToken, WidgetToken.id == WidgetSession.widget_token_id)
            .outerjoin(WidgetAgent, WidgetAgent.id == WidgetToken.widget_agent_id)
            .where(WidgetSession.widget_token_id.is_not(None))
        )
        conds = []
        if f.widget_token_id:
            try:
                conds.append(WidgetToken.id == UUID(str(f.widget_token_id)))
            except ValueError:
                conds.append(WidgetToken.id == UUID(int=0))
        if f.visitor_id:
            conds.append(WidgetSession.visitor_id.ilike(f"%{f.visitor_id}%"))
        if f.agent_name:
            conds.append(WidgetAgent.name.ilike(f"%{f.agent_name}%"))
        if f.from_dt is not None:
            conds.append(WidgetSession.created_at >= f.from_dt)
        if f.to_dt is not None:
            conds.append(WidgetSession.created_at < f.to_dt)
        if f.q:
            first_msg_sub = (
                select(WidgetMessage.content)
                .where(
                    WidgetMessage.widget_session_id == WidgetSession.id,
                    WidgetMessage.role == "user",
                )
                .order_by(WidgetMessage.created_at.asc())
                .limit(1)
                .scalar_subquery()
            )
            conds.append(or_(
                WidgetSession.title.ilike(f"%{f.q}%"),
                first_msg_sub.ilike(f"%{f.q}%"),
            ))
        if conds:
            stmt = stmt.where(and_(*conds))
        return int((await self._s.execute(stmt)).scalar_one())

    async def _last_messages_by_source(
        self, ids_by_source: dict[ChatLogSource, list[str]],
    ) -> _LastMessageIndex:
        """For each (source, session_id), return the latest message.

        One query per source keeps things simple and bounded by the
        page size (max 200 rows × 3 sources). Returns a custom index
        type that also exposes ``count_for(source, id)`` from a
        second per-source count query.
        """
        index = _LastMessageIndex()
        if ids_by_source[ChatLogSource.login]:
            stmt = (
                select(
                    Message.conversation_id,
                    Message.content,
                    Message.created_at,
                    func.count().over(partition_by=Message.conversation_id),
                )
                .where(
                    Message.conversation_id.in_(
                        [UUID(i) for i in ids_by_source[ChatLogSource.login]]
                    )
                )
                .order_by(Message.conversation_id, Message.created_at.desc())
            )
            rows = (await self._s.execute(stmt)).all()
            index.add(ChatLogSource.login, rows, key=lambda r: str(r[0]))

        if ids_by_source[ChatLogSource.public_share]:
            stmt = (
                select(
                    WidgetMessage.widget_session_id,
                    WidgetMessage.content,
                    WidgetMessage.created_at,
                    func.count().over(partition_by=WidgetMessage.widget_session_id),
                )
                .where(
                    WidgetMessage.widget_session_id.in_(
                        [UUID(i) for i in ids_by_source[ChatLogSource.public_share]]
                    )
                )
                .order_by(
                    WidgetMessage.widget_session_id,
                    WidgetMessage.created_at.desc(),
                )
            )
            rows = (await self._s.execute(stmt)).all()
            index.add(ChatLogSource.public_share, rows, key=lambda r: str(r[0]))

        if ids_by_source[ChatLogSource.widget_embed]:
            stmt = (
                select(
                    WidgetMessage.widget_session_id,
                    WidgetMessage.content,
                    WidgetMessage.created_at,
                    func.count().over(partition_by=WidgetMessage.widget_session_id),
                )
                .where(
                    WidgetMessage.widget_session_id.in_(
                        [UUID(i) for i in ids_by_source[ChatLogSource.widget_embed]]
                    )
                )
                .order_by(
                    WidgetMessage.widget_session_id,
                    WidgetMessage.created_at.desc(),
                )
            )
            rows = (await self._s.execute(stmt)).all()
            index.add(ChatLogSource.widget_embed, rows, key=lambda r: str(r[0]))

        return index


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------


@dataclass(slots=True)
class _Branch:
    rows: list[_Row]


def _merge_branches(
    branches: Iterable[_Branch], *, limit: int, offset: int,
) -> list[_Row]:
    """Flatten branches → sort by updated_at DESC → page."""
    merged: list[_Row] = []
    for b in branches:
        merged.extend(b.rows)
    merged.sort(key=lambda r: r.updated_at, reverse=True)
    return merged[offset:offset + limit]


def _preview(content: str | None) -> str | None:
    """Truncate + collapse whitespace for the list-view preview."""
    if not content:
        return None
    s = re.sub(r"\s+", " ", content).strip()
    if len(s) > _PREVIEW_MAX:
        s = s[: _PREVIEW_MAX - 1] + "…"
    return s


def _visitor_label(
    visitor: str, agent_name: str | None,
    slug: str | None = None, *, token_name: str | None = None,
) -> str:
    """Build the actor_label for non-login sources.

    The visitor_id is a UUID v4 (64 hex chars) — showing all of it
    in the table is noisy. We take the first 8 chars; admin can
    paste the full id from a "copy" button later if needed.
    """
    short = (visitor or "?")[:8]
    if token_name:
        return f"访客 {short} · {token_name}"
    if slug and agent_name:
        return f"访客 {short} · {agent_name} ({slug})"
    if agent_name:
        return f"访客 {short} · {agent_name}"
    return f"访客 {short}"


def _widget_message_to_out(m: WidgetMessage) -> MessageOut:
    """Adapt a ``WidgetMessage`` to the chat-page's ``MessageOut``.

    The two schemas share every field except ``conversation_id`` vs
    ``widget_session_id`` — the chat page's message bubble props
    only know ``conversation_id``, so we map at the boundary.
    """
    return MessageOut.model_validate({
        "id": m.id,
        "conversation_id": m.widget_session_id,
        "role": m.role,
        "content": m.content,
        "tool_calls": m.tool_calls,
        "tool_call_id": m.tool_call_id,
        "tokens_in": m.tokens_in,
        "tokens_out": m.tokens_out,
        "created_at": m.created_at,
    })


def _filter_applies(f: ChatLogListFilters, source: ChatLogSource) -> bool:
    """Decide whether a filter set can match rows from ``source``.

    Some filters target a specific source and would silently return
    false positives on others if applied blindly:

    - ``user_email``      → only login rows have a user
    - ``widget_token_id`` → only widget_embed rows tie to a token
    - ``visitor_id``      → only widget_sessions rows (both
      public_share and widget_embed) have a visitor_id

    Filters that DO apply across all sources (universal filters):
    - ``q`` (keyword), ``agent_name``, ``from_dt``, ``to_dt``
    """
    if source == ChatLogSource.login:
        # Login rows have a user but no visitor_id / token.
        if f.widget_token_id or f.visitor_id:
            return False
        return True
    if source == ChatLogSource.public_share:
        # public_share has a widget_agent (not a token) and a visitor.
        if f.user_email or f.widget_token_id:
            return False
        return True
    # widget_embed has a token, a visitor, and an agent.
    if f.user_email:
        return False
    return True


# ----------------------------------------------------------------------
# exception types — route layer maps these to HTTP status codes
# ----------------------------------------------------------------------


class _NotFound(Exception):
    """Raised when a (source, id) row is missing — route maps to 404."""


class _BadId(Exception):
    """Raised when the path id is not a valid UUID — route maps to 400."""

    def __init__(self, field: str, value: str) -> None:
        super().__init__(f"{field} is not a valid UUID: {value!r}")
        self.field = field
        self.value = value


# Exported so the route layer can `except` them without re-typing.
NotFound = _NotFound
BadId = _BadId


# ----------------------------------------------------------------------
# last-message + count cache
# ----------------------------------------------------------------------


class _LastMessageIndex:
    """Look up latest message content + total count per session.

    A single per-source query is run with a window function so each
    session gets its latest row plus its total count in one pass.
    """

    def __init__(self) -> None:
        self._content: dict[tuple[ChatLogSource, str], str] = {}
        self._count: dict[tuple[ChatLogSource, str], int] = {}

    def add(
        self, source: ChatLogSource, rows: Iterable[Any],
        *, key: Any,
    ) -> None:
        """Pick the latest message per session from ``rows``.

        ``rows`` shape per source: ``(session_id, content,
        created_at, count_over)``. The query's ``ORDER BY created_at
        DESC`` is best-effort — when two messages share a timestamp
        (common for messages inserted in the same transaction) the
        SQL engine returns them in storage/PK order, which is not
        the latest. We re-sort by ``created_at DESC`` in Python to
        get a stable answer.

        ``created_at`` ties fall back to row order (assistant was
        inserted *after* user in the test seed): index 0 in the
        window-function result is whoever Postgres returned first.
        Since we want the *latest*, we use ``-idx`` so the higher
        index wins on tie — that matches insertion order when
        timestamps collide.
        """
        per_session: dict[str, list[Any]] = {}
        for idx, r in enumerate(rows):
            sid = key(r)
            per_session.setdefault(sid, []).append((idx, r))
        for sid, group in per_session.items():
            # Sort by (created_at DESC, idx DESC) — highest index in
            # the result wins on timestamp tie.
            group.sort(key=lambda t: (t[1][2], t[0]), reverse=True)
            head = group[0][1]
            self._content[(source, sid)] = head[1] or ""
            self._count[(source, sid)] = int(head[3])

    def get(self, k: tuple[ChatLogSource, str]) -> str | None:
        return self._content.get(k)

    def count_for(self, source: ChatLogSource, sid: str) -> int:
        return self._count.get((source, sid), 0)
