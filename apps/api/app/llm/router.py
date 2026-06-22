# app/llm/router.py
"""LLM source router — weighted random selection + runtime retry +
circuit breaker.

Replaces `LLMRegistry.build()` as the entry point for the chat pipeline
(see `app.services.chat_service.ChatService`). The outer provider-fallback
loop (anthropic ↔ openai based on model-name sniff) still lives in
chat_service — the router lives *inside* it, providing per-provider
source failover.

What it does
------------
1. **Per-turn sticky selection**. Each `ResilientChatModel` instance
   corresponds to one Q&A turn. The first `_agenerate`/`_astream` call
   picks a source via weighted random; every subsequent call within
   the same turn reuses the same source. This keeps tool calls in a
   single turn on one provider (tool schema / context coherence) while
   letting different turns distribute load across sources.
2. **Weighted random selection** (on first call of a turn). Pick
   probability is proportional to
   `weight * (success_count + α) / (total_count + α)`, with α a smoothing
   constant that keeps cold-start sources at their full static weight.
3. **Runtime retry on transient errors**. HTTP 429 / 5xx / timeouts /
   connection errors → pick next source and try again. 4xx (auth,
   permission, validation) → propagate immediately (not retryable —
   switching source won't help). On retry success the new source
   becomes sticky for the rest of the turn.
4. **Circuit breaker**. After `consecutive_failures >= 5` the source
   is skipped for 60s (`circuit_open_until = now() + 60s`). First
   successful call closes the circuit and resets consecutive_failures.
   If a sticky source opens its circuit mid-turn, the next call falls
   back to a weighted pick.

Why a wrapper model
-------------------
The router returns a `ResilientChatModel` that *looks* like a regular
`BaseChatModel`. This means `bind_tools()`, `ainvoke()`, `astream()`
all work transparently — the jlmlh in `chat_agent.py` doesn't need to
know any of this exists.

Streaming retry semantics
-------------------------
For `_astream`, retry happens only on errors that surface **before** the
first chunk is yielded to the caller. Mid-stream errors propagate
(partial content is already in the user's UI; silently retrying would
duplicate output). For the chat pipeline this is fine — most failures
(auth, bad model, rate limit) surface before any token.

Test seam
---------
`LLMRouter(llm_factory=fn)` swaps the entire DB+selector+retry path for
a direct delegate to `fn(provider, model, **kwargs)`. The integration
test (`tests/integration/test_chat_flow.py`) uses this to patch in a
FakeMessagesListChatModel without touching DB rows.
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Callable, Optional, Sequence
from uuid import UUID

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.llm_source import LlmSource

logger = logging.getLogger(__name__)


# ----- error types --------------------------------------------------------

class UnknownProviderError(Exception):
    """The router doesn't know how to build for this provider."""


class NoAvailableSourceError(Exception):
    """No enabled, non-circuit-open source exists for the requested provider."""


class ProviderExhaustedError(Exception):
    """All candidate sources for this provider failed (or no source existed)."""


# ----- retry classification -----------------------------------------------

# HTTP codes / exception classes that mean "try the next source".
# Anything else propagates immediately — switching source won't fix a
# bad prompt or invalid auth.
_RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


def _try_import_retryable() -> tuple[type, ...]:
    """Best-effort import of the SDK exception classes we treat as
    transient. Wrapped in try/except so missing optional SDKs (one of
    openai/anthropic not installed) don't break the import."""
    classes: list[type] = []
    for module_name, names in (
        ("openai", ("APITimeoutError", "APIConnectionError", "InternalServerError", "RateLimitError")),
        ("anthropic", ("APITimeoutError", "APIConnectionError", "InternalServerError", "RateLimitError")),
        ("httpx", ("TimeoutException", "ConnectError", "NetworkError")),
    ):
        try:
            mod = __import__(module_name)
        except ImportError:
            continue
        for n in names:
            cls = getattr(mod, n, None)
            if isinstance(cls, type):
                classes.append(cls)
    return tuple(classes)


_RETRYABLE_EXC_TYPES = _try_import_retryable()


def is_retryable(exc: BaseException) -> bool:
    """True if this exception is transient and the router should try
    the next source."""
    # Walk the __cause__ chain — SDKs often wrap the original error.
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if _RETRYABLE_EXC_TYPES and isinstance(cur, _RETRYABLE_EXC_TYPES):
            return True
        # Status-code attribute is what most SDKs expose on the underlying
        # HTTP error. Walk it via __cause__ too.
        status = getattr(cur, "status_code", None) or getattr(cur, "status", None)
        if isinstance(status, int) and status in _RETRYABLE_HTTP_STATUSES:
            return True
        cur = cur.__cause__
    return False


# ----- source selection ---------------------------------------------------

# Smoothing constant for cold-start success-rate weighting. A fresh source
# with 0/0 hits stays at its full static weight, not at 0. Higher α =
# slower ramp-up but more stable.
_DEFAULT_ALPHA = 10

# Circuit-breaker parameters. After N consecutive failures, the source
# is skipped for K seconds. The first successful call clears both.
_CIRCUIT_FAILURE_THRESHOLD = 5
_CIRCUIT_COOLDOWN_SECONDS = 60


class SourceSelector:
    """Picks a single LlmSource for a given provider, with circuit-breaker
    filtering and success-rate-weighted random selection.

    All state is in the DB (LlmSource row) — the selector itself is
    stateless. Safe to instantiate per-request."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        alpha: int = _DEFAULT_ALPHA,
        rng: random.Random | None = None,
    ) -> None:
        self._session = session
        self._alpha = alpha
        self._rng = rng or random.Random()

    async def pick(
        self,
        provider: str,
        *,
        allowed_source_ids: Optional[Sequence[UUID | str]] = None,
    ) -> LlmSource | None:
        """Return one enabled, non-circuit-open source for the provider,
        selected with probability proportional to its effective weight.

        `allowed_source_ids` (optional) restricts the candidate pool. This
        is how an agent template carves up the global pool — see
        `agent_templates.llm_sources`. Empty / None = use all enabled
        sources for the provider (global pool).

        Returns None if no candidate exists (caller raises NoAvailableSourceError)."""
        now = datetime.now(timezone.utc)
        stmt = select(LlmSource).where(
            LlmSource.provider == provider,
            LlmSource.enabled == True,  # noqa: E712
            # Circuit-open filter: NULL or expired. The column is
            # TIMESTAMPTZ; SQLAlchemy compares against a Python
            # datetime directly.
            (LlmSource.circuit_open_until.is_(None)) | (LlmSource.circuit_open_until < now),
        )
        if allowed_source_ids:
            stmt = stmt.where(LlmSource.id.in_(
                [UUID(s) if not isinstance(s, UUID) else s for s in allowed_source_ids]
            ))
        rows = list(await self._session.scalars(stmt))
        if not rows:
            return None

        weights = [self._effective_weight(r) for r in rows]
        total = sum(weights)
        if total <= 0:
            # All sources have 0 effective weight (impossible with α>0
            # unless weight itself is 0 — defensive fallback).
            return self._rng.choice(rows)
        pick = self._rng.uniform(0.0, total)
        acc = 0.0
        for src, w in zip(rows, weights):
            acc += w
            if pick <= acc:
                return src
        return rows[-1]

    async def pick_any(
        self,
        *,
        allowed_source_ids: Optional[Sequence[UUID | str]] = None,
    ) -> LlmSource | None:
        """Pick any enabled source regardless of provider, weighted by
        effective weight. Used when the agent template attaches sources
        from multiple providers (e.g. an OpenAI source for DeepSeek plus
        an Anthropic source for Zhipu GLM) — without this, the chat
        pipeline would only ever hit one provider per turn.

        The caller uses the returned source's `provider` field to pick
        the right SDK via `LLMRouter.build(provider=src.provider, ...)`.
        Within a turn, `ResilientChatModel._pick_for_attempt` still
        filters retries by the same `self._provider` set at construction,
        so retry stays within the same SDK family (cross-SDK retry would
        require rebinding tools, which we don't do)."""
        now = datetime.now(timezone.utc)
        stmt = select(LlmSource).where(
            LlmSource.enabled == True,  # noqa: E712
            (LlmSource.circuit_open_until.is_(None)) | (LlmSource.circuit_open_until < now),
        )
        if allowed_source_ids:
            stmt = stmt.where(LlmSource.id.in_(
                [UUID(s) if not isinstance(s, UUID) else s for s in allowed_source_ids]
            ))
        rows = list(await self._session.scalars(stmt))
        if not rows:
            return None
        weights = [self._effective_weight(r) for r in rows]
        total = sum(weights)
        if total <= 0:
            return self._rng.choice(rows)
        pick = self._rng.uniform(0.0, total)
        acc = 0.0
        for src, w in zip(rows, weights):
            acc += w
            if pick <= acc:
                return src
        return rows[-1]

    def _effective_weight(self, source: LlmSource) -> float:
        """`weight * (success + α) / (total + α)` — success-rate weighted.

        Cold-start sources (0/0) keep their full static weight.
        Persistently failing sources trend toward 0 but are never fully
        excluded by this factor alone (the circuit breaker handles that)."""
        s = source.success_count
        f = source.failure_count
        n = s + f
        success_rate = (s + self._alpha) / (n + self._alpha) if n >= 0 else 1.0
        return max(0.0, float(source.weight) * success_rate)

    async def record_success(self, source: LlmSource) -> None:
        """Mark a successful call against `source`. Increments counters,
        resets consecutive_failures, closes the circuit if it was open."""
        source.success_count += 1
        source.consecutive_failures = 0
        source.circuit_open_until = None
        source.last_success_at = datetime.now(timezone.utc)
        # last_error stays — it's the last error we ever saw, useful for
        # debugging "why did this source look unhealthy yesterday?".
        await self._session.commit()

    async def record_failure(self, source: LlmSource, error: Exception) -> None:
        """Mark a failed call against `source`. Increments counters and
        opens the circuit if consecutive_failures hits the threshold."""
        source.failure_count += 1
        source.consecutive_failures += 1
        source.last_failure_at = datetime.now(timezone.utc)
        # Truncate long error messages — the column is Text but a stack
        # trace would push it over any reasonable size.
        msg = f"{type(error).__name__}: {error}"
        source.last_error = msg[:1000]
        if source.consecutive_failures >= _CIRCUIT_FAILURE_THRESHOLD:
            source.circuit_open_until = datetime.now(timezone.utc) + timedelta(
                seconds=_CIRCUIT_COOLDOWN_SECONDS,
            )
            logger.warning(
                "circuit OPEN for llm_source %s until %s (consecutive_failures=%d, last_error=%s)",
                source.name, source.circuit_open_until.isoformat(),
                source.consecutive_failures, source.last_error,
            )
        await self._session.commit()


# ----- router -------------------------------------------------------------

# A factory that builds a chat model from (provider, model) — same
# shape as the legacy llm_factory kwarg in ChatService. Used for tests
# and as the inner delegate when the router is constructed in
# "passthrough" mode (no DB).
LlmFactory = Callable[..., BaseChatModel]


class LLMRouter:
    """Routes a chat-model request to one of the DB-managed LlmSource
    rows. Returns a `ResilientChatModel` that handles the retry loop +
    source switching per call.

    In `passthrough` mode (when `llm_factory` is supplied at construction),
    the router skips the DB entirely and just calls the factory — this
    is the test seam used by `tests/integration/test_chat_flow.py`.
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        llm_factory: LlmFactory | None = None,
        max_attempts: int = 3,
        alpha: int = _DEFAULT_ALPHA,
    ) -> None:
        self._session = session
        self._llm_factory = llm_factory
        self._max_attempts = max_attempts
        self._alpha = alpha

    async def build(
        self, *, provider: str, model: str | None = None, **kwargs: Any,
    ) -> BaseChatModel:
        """Return a chat model for `provider`. If the router was
        constructed with an `llm_factory`, the factory wins — DB sources
        are ignored. Otherwise a `ResilientChatModel` is returned that
        does per-turn sticky pick + retry at call time.

        Each `ResilientChatModel` is a fresh per-turn instance — its
        first call picks a source via weighted random, and subsequent
        calls in the same turn reuse the same source. The factory / test
        seam ignores sticky behavior — tests patch in their own model
        and don't touch the DB."""
        if self._llm_factory is not None:
            # Test seam / passthrough mode. No DB, no retry, no source
            # switching. The factory decides.
            return self._llm_factory(provider=provider, model=model, **kwargs)
        return ResilientChatModel(
            router=self, provider=provider, model_name=model, kwargs=kwargs,
        )


# ----- resilient chat model -----------------------------------------------

class ResilientChatModel(BaseChatModel):
    """A BaseChatModel that picks one LlmSource per turn and sticks with
    it for the lifetime of this instance. Every `_agenerate`/`_astream`
    call within the same instance reuses the sticky source; transient
    errors fall through to a weighted pick and the new source becomes
    sticky for the rest of the turn. Records health stats on every call.

    `chat_service.py` constructs a fresh `ResilientChatModel` via
    `router.build()` per Q&A turn, so "per-turn" == "per-instance". The
    model exposes `bind_tools` via inheritance; the resulting
    RunnableBinding delegates back to our `_agenerate` / `_astream`,
    so `chat_agent.py` doesn't need to change."""

    # LangChain identifies chat models by `_llm_type` (used by serialization
    # and tooling). Pick a name that's distinct from real providers.
    # Note: `_llm_type` is an abstract @property on `BaseChatModel`, so it
    # must be defined as a property — a plain class attribute would leave
    # the abstract method unimplemented.
    @property
    def _llm_type(self) -> str:
        return "jlmlh-resilient"

    def __init__(
        self,
        *,
        router: LLMRouter,
        provider: str,
        model_name: str | None,
        kwargs: dict[str, Any],
    ) -> None:
        # BaseChatModel has its own __init__; pass nothing for its required
        # fields. We carry our own state as instance attrs.
        super().__init__()
        self._router = router
        self._provider = provider
        self._model_name = model_name
        self._kwargs = kwargs
        # Sticky source — set on the first call that lands a pick, reused
        # for every subsequent call in this turn. Stored by id so a
        # re-fetch can refresh the row (source might be disabled or
        # circuit-opened mid-turn). Cleared on transient failure so the
        # retry falls through to a fresh weighted pick.
        self._sticky_source_id: str | None = None
        # Per-template source pool. None = global pool (all enabled
        # sources); non-empty = restrict sticky + weighted picks to
        # this subset. Normalized to string ids at construction so the
        # hot path (sticky reload + selector.pick) only does set-membership
        # checks.
        allowed = kwargs.get("allowed_source_ids")
        if allowed:
            self._allowed_source_ids: set[str] | None = {
                str(s) if not isinstance(s, str) else s for s in allowed
            }
        else:
            self._allowed_source_ids = None

    # ----- LangChain-required overrides -----

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {
            "provider": self._provider,
            "model_name": self._model_name,
            "router_max_attempts": self._router._max_attempts,
            "sticky_source_id": self._sticky_source_id,
            "allowed_source_ids": (
                sorted(self._allowed_source_ids) if self._allowed_source_ids else None
            ),
        }

    def bind_tools(
        self,
        tools: Sequence[Any],
        **kwargs: Any,
    ) -> BaseChatModel:
        """Capture tool schemas and return a wrapper that forces the
        tool_use-aware call path.

        The base ``bind_tools`` raises ``NotImplementedError`` — providers
        must override it. We override to return a ``ToolAwareChatModel``
        wrapping THIS ``ResilientChatModel``. The wrapper sees the tools
        list at ``ainvoke`` time and reroutes ``_agenerate`` through the
        underlying ``_astream`` (which, for us, is ``ResilientChatModel._astream``
        — sticky source + retry preserved). This is what makes
        providers whose non-streaming path skips ``tool_use`` emission
        (e.g. ``MiniMax-M3``) actually call tools.

        Why not stash tools on ``self._kwargs`` and pass them into
        ``_build_underlying``? Because ``_agenerate`` is called via
        ``langchain_core.runnable.RunnableSequence`` → ``ainvoke`` →
        ``self._agenerate``, which then invokes the underlying's
        ``_agenerate`` directly — that path NEVER reaches our
        ``_build_underlying`` for tool-application purposes. The
        stream-detour has to live at the model the caller actually
        holds, i.e. the result of ``bind_tools``.

        The sticky source id is preserved on ``self`` so the tool-bound
        model stays on the same provider for the rest of the turn —
        retries fall back to a fresh weighted pick, same as without
        tools.

        Tools are passed as the *raw* ``BaseTool`` list to the wrapper;
        the wrapper forwards them to our ``_astream`` / ``_agenerate``
        which convert to provider-format via the underlying raw model's
        ``bind_tools`` (see ``_tools_call_kwargs``). This avoids
        requiring ``self._underlying.bind_tools`` to return a
        ``RunnableBinding`` — we control the wrapper's contract.
        """
        self._kwargs = {**self._kwargs, "tools": list(tools), **kwargs}
        from app.llm.tool_aware import ToolAwareChatModel
        return ToolAwareChatModel(underlying=self, tools=list(tools), tool_kwargs=kwargs)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Async entry point. Retry loop with source switching on
        retryable errors. Non-retryable errors propagate immediately so
        the chat_service surfaces `error: agent_error` instead of
        burning through sources.

        Per-turn sticky: the first call picks a source via the weighted
        selector and stores it on `self._sticky_source_id`. Subsequent
        calls within the same instance (i.e. same Q&A turn) re-fetch
        that source by id — re-checking enabled/circuit state, since
        the admin may have changed it between calls — and try it first.
        On a retryable failure we clear the sticky and fall through to
        a fresh weighted pick; the new source becomes sticky for the
        rest of the turn."""
        selector = SourceSelector(self._router._session, alpha=self._router._alpha)
        attempted_ids: set[str] = set()
        last_error: Exception | None = None

        for attempt in range(self._router._max_attempts):
            source = await self._pick_for_attempt(selector, attempted_ids)
            if source is None:
                # Either no source exists, or we exhausted the candidate
                # set without exhausting `max_attempts`. Either way: stop.
                break
            attempted_ids.add(str(source.id))

            underlying = self._build_underlying(source)
            # If tools were captured via bind_tools, convert them to the
            # raw provider's expected format (e.g. Anthropic tool dicts)
            # and pass them through kwargs. The wrapper above us reroutes
            # _agenerate → _astream anyway, but the underlying raw model
            # (ChatAnthropic / ChatOpenAI) needs the tools kwarg on the
            # request payload — which it gets only if we forward it here.
            call_kwargs = self._tools_call_kwargs(underlying, kwargs)
            try:
                result = await underlying._agenerate(
                    messages, stop=stop, run_manager=run_manager, **call_kwargs,
                )
            except Exception as e:
                last_error = e
                if is_retryable(e):
                    logger.info(
                        "llm source %s failed transiently (%s); switching source",
                        source.name, type(e).__name__,
                    )
                    await selector.record_failure(source, e)
                    # Clear sticky so the next attempt in this turn (and
                    # any subsequent call in the same instance) picks a
                    # fresh source via the weighted pool.
                    self._sticky_source_id = None
                    continue
                # Non-retryable — propagate. Still record the failure so
                # admin can see persistent auth errors in the table.
                await selector.record_failure(source, e)
                raise

            await selector.record_success(source)
            return result

        # All attempts exhausted (or no source existed).
        self._sticky_source_id = None
        if last_error is not None:
            raise ProviderExhaustedError(
                f"all {self._provider} sources failed; last error: {last_error}"
            ) from last_error
        raise NoAvailableSourceError(
            f"no enabled {self._provider} source available"
        )

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        """Streaming entry point. Mirrors `_agenerate` but yields chunks
        from the underlying LLM's stream. Retries only on errors that
        surface BEFORE the first chunk is yielded — once the user has
        seen partial content, switching source would duplicate it.

        Sticky behavior is the same as `_agenerate`: first call picks,
        subsequent calls reuse; retryable failure mid-stream-open clears
        sticky and re-picks via the weighted pool."""
        selector = SourceSelector(self._router._session, alpha=self._router._alpha)
        attempted_ids: set[str] = set()
        last_error: Exception | None = None

        for attempt in range(self._router._max_attempts):
            source = await self._pick_for_attempt(selector, attempted_ids)
            if source is None:
                break
            attempted_ids.add(str(source.id))

            underlying = self._build_underlying(source)
            call_kwargs = self._tools_call_kwargs(underlying, kwargs)
            yielded_any = False
            try:
                # _astream yields ChatGenerationChunk (the contract).
                # ToolAwareChatModel handles tool binding internally.
                async for chunk in underlying._astream(
                    messages, stop=stop, run_manager=run_manager, **call_kwargs,
                ):
                    if not yielded_any:
                        await selector.record_success(source)
                        yielded_any = True
                    yield chunk
                if not yielded_any:
                    # Stream ended without yielding anything — treat as
                    # success (empty response is a valid model output).
                    await selector.record_success(source)
                return
            except Exception as e:
                if yielded_any:
                    # User already saw partial content. Don't retry —
                    # record and propagate.
                    await selector.record_failure(source, e)
                    raise
                last_error = e
                if is_retryable(e):
                    logger.info(
                        "llm source %s failed transiently during stream open (%s); switching source",
                        source.name, type(e).__name__,
                    )
                    await selector.record_failure(source, e)
                    self._sticky_source_id = None
                    continue
                await selector.record_failure(source, e)
                raise

        self._sticky_source_id = None
        if last_error is not None:
            raise ProviderExhaustedError(
                f"all {self._provider} sources failed; last error: {last_error}"
            ) from last_error
        raise NoAvailableSourceError(
            f"no enabled {self._provider} source available"
        )

    # LangChain v0.2 still calls _generate for sync code paths. Delegate
    # to the async path — the chat pipeline is async-only, so this is
    # mostly a safety net for tooling that introspects the model.
    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        import asyncio
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
        if loop.is_running():
            # Can't block a running loop. Fall back to a fresh one.
            return asyncio.run(self._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs,
            ))
        return loop.run_until_complete(self._agenerate(
            messages, stop=stop, run_manager=run_manager, **kwargs,
        ))

    # ----- helpers -----

    async def _pick_for_attempt(
        self,
        selector: "SourceSelector",
        attempted_ids: set[str],
    ) -> LlmSource | None:
        """Pick which LlmSource to try on this retry attempt.

        Per-turn sticky: if a previous call in this instance picked a
        source, re-fetch that source by id (re-checking enabled + circuit
        state — admin might have changed it between calls) and try it
        first. If it's gone / disabled / circuit-open / **no longer in
        the agent's allowed set** (admin changed template mid-turn),
        fall through to a weighted pick from the (restricted) pool.
        The returned source's id is stored as the new sticky for
        subsequent calls in this turn."""
        if self._sticky_source_id is not None:
            sticky = await self._load_specific_source(self._sticky_source_id)
            if sticky is not None and str(sticky.id) not in attempted_ids:
                if (self._allowed_source_ids is not None
                        and str(sticky.id) not in self._allowed_source_ids):
                    logger.warning(
                        "sticky llm_source %s not in agent's allowed set; falling through",
                        sticky.name,
                    )
                else:
                    return sticky
            # Sticky source is gone/disabled/circuit-open/excluded (or
            # already attempted this call). Drop it and pick fresh.
            self._sticky_source_id = None
        src = await selector.pick(
            self._provider,
            allowed_source_ids=self._allowed_source_ids,
        )
        if src is not None:
            self._sticky_source_id = str(src.id)
        return src

    async def _load_specific_source(self, source_id: str) -> LlmSource | None:
        """Re-fetch an LlmSource by id and confirm it's currently usable
        (enabled + circuit closed). Returns None if the row is missing,
        disabled, or has its circuit breaker still open. Logs a warning
        on each rejection path so the admin can diagnose why a sticky
        source isn't being honored."""
        source = await self._router._session.get(LlmSource, source_id)
        if source is None:
            logger.warning(
                "sticky llm_source %s not found; falling through to weighted pool",
                source_id,
            )
            return None
        if not source.enabled:
            logger.warning(
                "sticky llm_source %s is disabled; falling through to weighted pool",
                source.name,
            )
            return None
        if source.circuit_open_until is not None and source.circuit_open_until > datetime.now(timezone.utc):
            logger.warning(
                "sticky llm_source %s has open circuit until %s; falling through to weighted pool",
                source.name, source.circuit_open_until.isoformat(),
            )
            return None
        return source

    def _build_underlying(self, source: LlmSource) -> BaseChatModel:
        """Build the real chat model from a chosen source. Delegates to
        LLMRegistry.build_from_source so provider-specific logic stays
        in the provider modules.

        Returns the raw provider model (e.g. ``ChatAnthropic``) — the
        tool-use stream-detour is applied at the ``bind_tools`` layer
        (see ``bind_tools``), not here. Wrapping here too would nest
        two ``ToolAwareChatModel`` instances.

        Model name tracks the source: ``source.default_model`` (what the
        admin actually configured) wins over the caller-supplied
        ``self._model_name`` (frozen at construction from the first
        pick). Without this, when the sticky-fallback retry lands on a
        different source than the first call — same provider, different
        upstream API, e.g. M3-O → dp — the previous source's model name
        gets sent to the new source's base_url, and the upstream rejects
        it (e.g. DeepSeek 400 on ``MiniMax-M3``).
        """
        from app.llm.registry import LLMRegistry
        registry = LLMRegistry.__new__(LLMRegistry)  # avoid re-reading settings
        model_for_source = source.default_model or self._model_name
        return registry.build_from_source(
            source, model=model_for_source, **self._provider_kwargs(),
        )

    def _tools_call_kwargs(
        self, underlying: BaseChatModel, call_kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the kwargs dict for one underlying call, converting
        captured BaseTool schemas into the raw provider's expected
        format if tools are bound.

        When ``self._kwargs['tools']`` is empty (plain chat), return
        ``call_kwargs`` unchanged. Otherwise call ``underlying.bind_tools``
        once to leverage the provider's schema conversion, extract the
        provider-format ``tools`` list from the resulting binding, and
        merge it into ``call_kwargs`` under ``tools=``.

        We DON'T replace ``call_kwargs['tools']`` if the caller already
        supplied one — that would be a caller bug, not our concern. We
        only add ``tools=`` when the caller didn't, so the upstream
        provider still receives the schema.
        """
        base_tools = self._kwargs.get("tools")
        if not base_tools:
            return call_kwargs
        # Convert via the raw provider's bind_tools — it knows the schema.
        # We only care about the resulting ``tools`` payload, not the
        # binding object.
        bound = underlying.bind_tools(list(base_tools))
        provider_tools = bound.kwargs.get("tools") if hasattr(bound, "kwargs") else None
        if not provider_tools:
            # Provider didn't convert (defensive) — pass BaseTool list
            # through; some providers tolerate it.
            provider_tools = list(base_tools)
        merged = dict(call_kwargs)
        merged.setdefault("tools", provider_tools)
        return merged

    def _convert_tools_for_call(self, underlying: BaseChatModel) -> list | None:
        """Deprecated. Use ``_tools_call_kwargs`` instead. Kept for
        API stability — returns ``None`` because the conversion is now
        done inline in ``_agenerate`` / ``_astream`` via ``bind_tools``."""
        return None

    def _provider_kwargs(self) -> dict[str, Any]:
        """Provider-build kwargs (no `tools` — those are bound separately
        via bind_tools after construction; no `allowed_source_ids` —
        that's a router-level filter, not an upstream-model parameter)."""
        return {
            k: v for k, v in self._kwargs.items()
            if k not in ("tools", "allowed_source_ids")
        }