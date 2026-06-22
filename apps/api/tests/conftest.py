# tests/conftest.py
import os
import asyncio
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.main import app
from app.models.base import Base
# Import from app.core.db (not app.api.deps) so this conftest loads even before
# deps.py is created in a later task. The function reference is identical.
from app.core.db import get_session


# Default to PG (mcp_servers.args: JSONB trips sqlite). Override with
# TEST_SQLITE=1 to force the legacy in-memory sqlite path for tests that
# don't touch JSONB columns.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://app:app@db:5432/app_test",
)


@pytest_asyncio.fixture
async def test_engine():
    url = (
        "sqlite+aiosqlite:///:memory:"
        if os.environ.get("TEST_SQLITE") == "1"
        else TEST_DATABASE_URL
    )
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine) -> AsyncSession:
    SessionLocal = async_sessionmaker(test_engine, expire_on_commit=False)
    async with SessionLocal() as s:
        yield s


@pytest_asyncio.fixture
async def client(test_engine):
    SessionLocal = async_sessionmaker(test_engine, expire_on_commit=False)

    async def override_session():
        async with SessionLocal() as s:
            yield s

    app.dependency_overrides[get_session] = override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
