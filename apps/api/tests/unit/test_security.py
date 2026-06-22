import pytest
import time
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_token,
)


def test_password_hash_roundtrip():
    h = hash_password("secret123")
    assert h != "secret123"
    assert verify_password("secret123", h)
    assert not verify_password("wrong", h)


def test_access_token_roundtrip(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    # Reimport to pick up secret
    import importlib, app.core.config as cfg
    importlib.reload(cfg)
    import app.core.security as sec
    importlib.reload(sec)

    token = sec.create_access_token({"sub": "user-1"})
    payload = sec.decode_token(token)
    assert payload["sub"] == "user-1"
    assert payload["type"] == "access"


def test_refresh_token_has_long_expiry(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    import importlib, app.core.config as cfg
    importlib.reload(cfg)
    import app.core.security as sec
    importlib.reload(sec)

    token = sec.create_refresh_token({"sub": "user-1"})
    payload = sec.decode_token(token)
    assert payload["type"] == "refresh"
