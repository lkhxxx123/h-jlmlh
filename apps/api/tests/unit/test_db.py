import pytest
from app.core.db import build_engine, AsyncSessionLocal


def test_engine_factory_returns_callable():
    assert callable(build_engine)


def test_async_session_local_is_sessionmaker():
    from sqlalchemy.ext.asyncio import async_sessionmaker
    assert isinstance(AsyncSessionLocal, async_sessionmaker)
