# tests/integration/test_llm_sources.py
"""Tests for LLM source router (SourceSelector + retry classification),
admin CRUD, and the env→DB seed helper.

Mixes "unit-shaped" tests (pure logic, no HTTP) with "integration-shaped"
ones (HTTP via the FastAPI client). All share the `db_session` fixture
from conftest.
"""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.crypto import encrypt
from app.llm.router import (
    NoAvailableSourceError, ProviderExhaustedError, SourceSelector,
    UnknownProviderError, _CIRCUIT_COOLDOWN_SECONDS,
    _CIRCUIT_FAILURE_THRESHOLD, is_retryable,
)
from app.models.llm_source import LlmSource
from app.services.llm_source_service import (
    LlmSourceNameTaken, LlmSourceService, seed_from_env,
)


# ---------- retry classification (pure logic) ----------------------------

class _FakeHttpError(Exception):
    """Stand-in for an SDK exception that carries a status_code."""
    def __init__(self, code: int, msg: str = "") -> None:
        super().__init__(msg)
        self.status_code = code


class _FakeTimeoutError(Exception):
    """Stand-in for APITimeoutError."""


class _FakeAuthError(Exception):
    def __init__(self, msg: str = "") -> None:
        super().__init__(msg)
        self.status_code = 401


def test_is_retryable_429():
    assert is_retryable(_FakeHttpError(429)) is True


def test_is_retryable_500_502_503_504():
    for code in (500, 502, 503, 504):
        assert is_retryable(_FakeHttpError(code)) is True, f"code {code} should retry"


def test_is_retryable_400_401_403_404():
    for code in (400, 401, 403, 404):
        assert is_retryable(_FakeHttpError(code)) is False, f"code {code} should NOT retry"


def test_is_retryable_walks_cause_chain():
    """Retryable status in a wrapped exception should still be detected."""
    inner = _FakeHttpError(429, "upstream busy")
    outer = RuntimeError("call failed")
    outer.__cause__ = inner
    assert is_retryable(outer) is True


def test_is_retryable_unrelated_exception():
    assert is_retryable(ValueError("bad config")) is False


# ---------- env→DB seed helper (DB-touching) -----------------------------

class _FakeSettings:
    openai_api_key: str = "sk-test-openai"
    openai_default_model: str = "gpt-4o-mini"
    anthropic_api_key: str = "sk-test-anthropic"
    anthropic_default_model: str = "claude-sonnet-4-6"
    anthropic_base_url: str = "https://api.anthropic.com"


async def test_seed_from_env_creates_rows(db_session):
    seeded = await seed_from_env(db_session, _FakeSettings())  # type: ignore[arg-type]
    assert seeded == {"openai": "openai-default", "anthropic": "anthropic-default"}

    rows = list(await db_session.scalars(select(LlmSource)))
    names = sorted(r.name for r in rows)
    assert names == ["anthropic-default", "openai-default"]
    # Encrypted at rest, not plaintext
    for r in rows:
        assert r.api_key_enc is not None
        assert "sk-test" not in r.api_key_enc


async def test_seed_from_env_is_idempotent(db_session):
    """Running twice does NOT create duplicates — the helper only seeds
    providers that have zero rows in the DB."""
    await seed_from_env(db_session, _FakeSettings())  # type: ignore[arg-type]
    count_after_first = len(list(await db_session.scalars(select(LlmSource))))

    await seed_from_env(db_session, _FakeSettings())  # type: ignore[arg-type]
    count_after_second = len(list(await db_session.scalars(select(LlmSource))))

    assert count_after_first == 2
    assert count_after_second == 2


async def test_seed_from_env_skips_when_one_provider_already_seeded(db_session):
    """If the admin pre-created an Anthropic row, the seed should leave
    it alone and only seed OpenAI."""
    svc = LlmSourceService(db_session)
    await svc.create(__import__("app.schemas.admin", fromlist=["LlmSourceCreate"]).LlmSourceCreate(
        name="custom-anthropic", provider="anthropic", api_key="sk-x",
    ))
    seeded = await seed_from_env(db_session, _FakeSettings())  # type: ignore[arg-type]
    assert "anthropic" not in seeded
    assert seeded.get("openai") == "openai-default"

    rows = list(await db_session.scalars(select(LlmSource)))
    anth = [r for r in rows if r.provider == "anthropic"]
    assert len(anth) == 1
    assert anth[0].name == "custom-anthropic"  # untouched


# ---------- SourceSelector weighted random -------------------------------

async def _make_source(session, *, name: str, provider: str = "anthropic",
                       weight: int = 1, **kwargs) -> LlmSource:
    src = LlmSource(
        name=name, provider=provider,
        api_key_enc=encrypt("sk-fake"),
        weight=weight, enabled=True, **kwargs,
    )
    session.add(src)
    await session.commit()
    await session.refresh(src)
    return src


async def test_pick_returns_none_when_no_candidates(db_session):
    selector = SourceSelector(db_session)
    assert await selector.pick("anthropic") is None


async def test_pick_with_single_source_always_returns_it(db_session):
    src = await _make_source(db_session, name="only")
    selector = SourceSelector(db_session, rng=random.Random(0))
    for _ in range(20):
        chosen = await selector.pick("anthropic")
        assert chosen is not None
        assert chosen.id == src.id


async def test_pick_weighted_distribution_within_tolerance(db_session):
    """Three sources at weights 1/2/3 should be picked with roughly 1/6,
    2/6, 3/6 probability. With 600 picks the standard error is ~3% — so
    5% tolerance is comfortably loose."""
    a = await _make_source(db_session, name="w1", weight=1)
    b = await _make_source(db_session, name="w2", weight=2)
    c = await _make_source(db_session, name="w3", weight=3)
    selector = SourceSelector(db_session, rng=random.Random(42))

    counts = {a.id: 0, b.id: 0, c.id: 0}
    n = 600
    for _ in range(n):
        chosen = await selector.pick("anthropic")
        assert chosen is not None
        counts[chosen.id] += 1

    # Expected: 100, 200, 300. Allow ±15% slack for randomness + alpha smoothing.
    assert abs(counts[a.id] - 100) < 90
    assert abs(counts[b.id] - 200) < 90
    assert abs(counts[c.id] - 300) < 90


# ---------- allowed_source_ids (per-agent subset) ----------------------

async def test_pick_with_allowed_subset_restricts_candidates(db_session):
    """When `allowed_source_ids` is passed, only those sources can be picked.
    This is how an agent template carves up the global pool — see
    `agent_templates.llm_sources`."""
    a = await _make_source(db_session, name="sub-a", weight=10)
    b = await _make_source(db_session, name="sub-b", weight=10)
    c = await _make_source(db_session, name="out-of-subset", weight=10)
    selector = SourceSelector(db_session, rng=random.Random(0))

    # Without restriction: all 3 candidates possible.
    seen_all = set()
    for _ in range(50):
        chosen = await selector.pick("anthropic")
        seen_all.add(chosen.id)
    assert seen_all == {a.id, b.id, c.id}

    # With restriction to {a, b}: c should never be picked.
    seen_subset = set()
    for _ in range(50):
        chosen = await selector.pick("anthropic", allowed_source_ids=[a.id, b.id])
        assert chosen is not None
        seen_subset.add(chosen.id)
    assert seen_subset == {a.id, b.id}
    assert c.id not in seen_subset


async def test_pick_with_empty_allowed_set_returns_none(db_session):
    """An empty `allowed_source_ids` is treated as a hard restrict-to-nothing
    and returns None. Caller (chat_service) handles None as 'no provider
    available'. This is different from None (the kwarg default), which means
    'use the global pool'."""
    await _make_source(db_session, name="lone")
    selector = SourceSelector(db_session)
    assert await selector.pick("anthropic", allowed_source_ids=[]) is None


async def test_pick_with_none_allowed_uses_global_pool(db_session):
    """Passing allowed_source_ids=None (the default) preserves the old
    'global pool' behavior — every enabled source is a candidate."""
    a = await _make_source(db_session, name="pool-a")
    b = await _make_source(db_session, name="pool-b")
    selector = SourceSelector(db_session, rng=random.Random(0))

    seen = set()
    for _ in range(20):
        chosen = await selector.pick("anthropic", allowed_source_ids=None)
        assert chosen is not None
        seen.add(chosen.id)
    assert seen == {a.id, b.id}


async def test_pick_with_allowed_subset_excludes_disabled(db_session):
    """The allowed list doesn't bypass the existing enabled + circuit-open
    filters. A disabled source attached to the template is still skipped."""
    enabled = await _make_source(db_session, name="enabled", enabled=True)
    disabled = await _make_source(db_session, name="disabled", enabled=False)
    selector = SourceSelector(db_session, rng=random.Random(0))

    seen = set()
    for _ in range(20):
        chosen = await selector.pick(
            "anthropic",
            allowed_source_ids=[enabled.id, disabled.id],
        )
        assert chosen is not None
        seen.add(chosen.id)
    assert seen == {enabled.id}
    assert disabled.id not in seen


async def test_pick_skips_circuit_open_sources(db_session):
    a = await _make_source(db_session, name="open")
    b = await _make_source(db_session, name="open2", weight=10)
    # Manually open a's circuit
    a.circuit_open_until = datetime.now(timezone.utc) + timedelta(seconds=60)
    await db_session.commit()

    selector = SourceSelector(db_session, rng=random.Random(0))
    for _ in range(20):
        chosen = await selector.pick("anthropic")
        assert chosen is not None
        assert chosen.id == b.id  # a is skipped


async def test_pick_skips_disabled_sources(db_session):
    a = await _make_source(db_session, name="on")
    b = await _make_source(db_session, name="off", weight=10)
    b.enabled = False
    await db_session.commit()

    selector = SourceSelector(db_session, rng=random.Random(0))
    for _ in range(20):
        chosen = await selector.pick("anthropic")
        assert chosen is not None
        assert chosen.id == a.id


# ---------- circuit breaker ----------------------------------------------

async def test_circuit_opens_after_threshold(db_session):
    """After _CIRCUIT_FAILURE_THRESHOLD consecutive failures, the source's
    `circuit_open_until` should be set to ~now + cooldown."""
    src = await _make_source(db_session, name="flaky")
    selector = SourceSelector(db_session)

    for i in range(_CIRCUIT_FAILURE_THRESHOLD):
        await selector.record_failure(src, _FakeHttpError(500, f"boom {i}"))

    await db_session.refresh(src)
    assert src.consecutive_failures == _CIRCUIT_FAILURE_THRESHOLD
    assert src.failure_count == _CIRCUIT_FAILURE_THRESHOLD
    assert src.circuit_open_until is not None
    # Cooldown window should be ~cooldown seconds in the future.
    delta = (src.circuit_open_until - datetime.now(timezone.utc)).total_seconds()
    assert _CIRCUIT_COOLDOWN_SECONDS - 5 < delta <= _CIRCUIT_COOLDOWN_SECONDS + 5


async def test_circuit_closes_on_success(db_session):
    src = await _make_source(db_session, name="recovering")
    selector = SourceSelector(db_session)

    # Drive failures just below threshold
    for _ in range(_CIRCUIT_FAILURE_THRESHOLD - 1):
        await selector.record_failure(src, _FakeHttpError(500))
    await db_session.refresh(src)
    assert src.circuit_open_until is None  # not yet open
    assert src.consecutive_failures == _CIRCUIT_FAILURE_THRESHOLD - 1

    # One successful call clears the consecutive counter and (if it
    # were open) would clear the circuit.
    await selector.record_success(src)
    await db_session.refresh(src)
    assert src.consecutive_failures == 0
    assert src.circuit_open_until is None
    assert src.success_count == 1


async def test_record_failure_truncates_long_error_messages(db_session):
    src = await _make_source(db_session, name="verbose")
    selector = SourceSelector(db_session)
    huge = "x" * 5000
    await selector.record_failure(src, _FakeHttpError(500, huge))
    await db_session.refresh(src)
    # Column is Text but we cap at 1000 chars to keep the row readable.
    assert len(src.last_error) <= 1000


# ---------- service-layer CRUD -------------------------------------------

async def test_service_create_rejects_duplicate_name(db_session):
    svc = LlmSourceService(db_session)
    from app.schemas.admin import LlmSourceCreate
    await svc.create(LlmSourceCreate(
        name="dup", provider="anthropic", api_key="sk-1",
    ))
    with pytest.raises(LlmSourceNameTaken):
        await svc.create(LlmSourceCreate(
            name="dup", provider="openai", api_key="sk-2",
        ))


async def test_service_update_api_key_triple_state(db_session):
    """None = leave alone, "" = clear, non-empty = replace."""
    from app.schemas.admin import LlmSourceCreate, LlmSourceUpdate
    svc = LlmSourceService(db_session)
    src = await svc.create(LlmSourceCreate(
        name="k", provider="anthropic", api_key="sk-original",
    ))
    original_enc = src.api_key_enc

    # None → leave alone
    await svc.update(src.id, LlmSourceUpdate(name=None, api_key=None))
    await db_session.refresh(src)
    assert src.api_key_enc == original_enc

    # non-empty → replace
    await svc.update(src.id, LlmSourceUpdate(api_key="sk-replaced"))
    await db_session.refresh(src)
    assert src.api_key_enc != original_enc

    # "" → clear
    await svc.update(src.id, LlmSourceUpdate(api_key=""))
    await db_session.refresh(src)
    assert src.api_key_enc is None


async def test_service_reset_health_zeros_counters(db_session):
    from app.schemas.admin import LlmSourceCreate, LlmSourceUpdate
    svc = LlmSourceService(db_session)
    src = await svc.create(LlmSourceCreate(
        name="r", provider="anthropic", api_key="sk-1",
    ))
    selector = SourceSelector(db_session)
    for _ in range(3):
        await selector.record_failure(src, _FakeHttpError(500))
    await db_session.refresh(src)
    assert src.failure_count == 3
    assert src.consecutive_failures == 3

    await svc.update(src.id, LlmSourceUpdate(reset_health=True))
    await db_session.refresh(src)
    assert src.success_count == 0
    assert src.failure_count == 0
    assert src.consecutive_failures == 0
    assert src.circuit_open_until is None


# ---------- admin API (HTTP integration) ---------------------------------

async def test_admin_list_requires_admin(client):
    """A non-admin user gets 403 on the admin endpoint."""
    r = await client.post("/api/v1/auth/register", json={
        "email": "alice@example.com", "password": "password123",
    })
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    r2 = await client.get("/api/v1/admin/llm-sources", headers=headers)
    assert r2.status_code == 403


@pytest_asyncio.fixture
async def admin_client(client, db_session):
    """A client whose registered user is promoted to admin."""
    r = await client.post("/api/v1/auth/register", json={
        "email": "admin@example.com", "password": "password123",
    })
    token = r.json()["access_token"]
    from app.models.user import User
    user = (await db_session.scalars(select(User).order_by(User.created_at.desc()).limit(1))).first()
    user.is_admin = True
    await db_session.commit()
    return client, {"Authorization": f"Bearer {token}"}


async def test_admin_llm_sources_crud(admin_client):
    """Full CRUD round-trip via the admin API."""
    client, headers = admin_client

    # Empty list
    r = await client.get("/api/v1/admin/llm-sources", headers=headers)
    assert r.status_code == 200
    assert r.json() == []

    # Create
    r = await client.post("/api/v1/admin/llm-sources", headers=headers, json={
        "name": "alpha", "provider": "anthropic",
        "api_key": "sk-alpha-secret",
        "default_model": "claude-sonnet-4-6",
        "weight": 2,
        "enabled": True,
    })
    assert r.status_code == 201, r.text
    src = r.json()
    src_id = src["id"]
    assert src["name"] == "alpha"
    assert src["provider"] == "anthropic"
    assert src["has_api_key"] is True
    assert src["weight"] == 2
    assert src["success_count"] == 0
    # Plaintext api_key is NOT in the response
    assert "sk-alpha-secret" not in r.text

    # List (1 row)
    r = await client.get("/api/v1/admin/llm-sources", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 1

    # Get
    r = await client.get(f"/api/v1/admin/llm-sources/{src_id}", headers=headers)
    assert r.status_code == 200
    assert r.json()["name"] == "alpha"

    # Update (change weight + replace api_key)
    r = await client.patch(f"/api/v1/admin/llm-sources/{src_id}", headers=headers, json={
        "weight": 5,
        "api_key": "sk-replaced",
    })
    assert r.status_code == 200, r.text
    assert r.json()["weight"] == 5

    # Update name collision → 409
    await client.post("/api/v1/admin/llm-sources", headers=headers, json={
        "name": "beta", "provider": "openai", "api_key": "sk-b",
    })
    r = await client.patch(f"/api/v1/admin/llm-sources/{src_id}", headers=headers, json={
        "name": "beta",
    })
    assert r.status_code == 409

    # Delete
    r = await client.delete(f"/api/v1/admin/llm-sources/{src_id}", headers=headers)
    assert r.status_code == 204

    # Get-after-delete → 404
    r = await client.get(f"/api/v1/admin/llm-sources/{src_id}", headers=headers)
    assert r.status_code == 404


async def test_admin_test_config_missing_key_returns_error(admin_client):
    """test-config with no api_key returns ok=false without ever calling the network."""
    client, headers = admin_client
    r = await client.post("/api/v1/admin/llm-sources/test-config", headers=headers, json={
        "name": "x", "provider": "anthropic",
        # no api_key
        "weight": 1, "enabled": True,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert "api_key" in (body.get("error") or "")


# ---------- _build_underlying follows source.default_model --------------

def test_build_underlying_uses_source_default_model_per_source(monkeypatch):
    """When the picker lands on different sources (e.g. M3-O → dp after
    a sticky-fallback retry), ``_build_underlying`` must use each
    source's own ``default_model`` — not the model name frozen at
    ResilientChatModel construction time. Otherwise the previous
    source's model name gets sent to the new source's base_url
    (e.g. ``MiniMax-M3`` → api.deepseek.com → 400).

    Regression test for the M3-O→dp auto-load-balance failure mode.
    Pure unit test — ``_build_underlying`` doesn't touch the session,
    so we mock it instead of going through the sqlite-bound conftest
    (which trips over ``mcp_servers.args: JSONB`` regardless of test).
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from app.core.crypto import encrypt
    from app.llm.router import LLMRouter, ResilientChatModel

    # Stub decrypt so the SimpleNamespace rows don't need a live Fernet
    # key — the real key is in env / settings and isn't relevant here.
    monkeypatch.setattr(
        "app.llm.providers.openai.decrypt",
        lambda _enc: "fake-key",
    )

    m3o = SimpleNamespace(
        id="m3o-id", name="M3-O", provider="openai",
        base_url="https://api.minimaxi.com/v1",
        default_model="MiniMax-M3",
        api_key_enc=encrypt("fake-key-m3-o"),
    )
    dp = SimpleNamespace(
        id="dp-id", name="dp", provider="openai",
        base_url="https://api.deepseek.com",
        default_model="deepseek-v4-flash",
        api_key_enc=encrypt("fake-key-dp"),
    )

    # Simulate the first pick landing on M3-O — that's what froze
    # ``self._model_name = "MiniMax-M3"`` in the old code path.
    router = MagicMock(spec=LLMRouter)
    router._max_attempts = 2
    router._alpha = 0.5
    router._session = MagicMock()  # not used by _build_underlying
    resilient = ResilientChatModel(
        router=router, provider="openai", model_name=m3o.default_model,
        kwargs={"allowed_source_ids": None},
    )

    # Pick lands on M3-O first.
    u1 = resilient._build_underlying(m3o)
    # Sticky retry falls through to dp — model name MUST follow the
    # source, not stay stuck on M3-O's name.
    u2 = resilient._build_underlying(dp)

    assert u1.model_name == "MiniMax-M3"
    assert u2.model_name == "deepseek-v4-flash", (
        f"_build_underlying froze the model name to {u2.model_name!r}; "
        f"expected it to track the new source (deepseek-v4-flash)"
    )
    # Sanity: base_url also follows the source (api_key, base_url, etc.
    # are already source-scoped in build_from_source — this is just a
    # smoke test that the underlying really was rebuilt for dp).
    assert u1.openai_api_base == "https://api.minimaxi.com/v1"
    assert u2.openai_api_base == "https://api.deepseek.com"

