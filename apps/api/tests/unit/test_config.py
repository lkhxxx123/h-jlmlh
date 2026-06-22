import os
import pytest
from app.core.config import Settings


def test_settings_loads_from_env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    s = Settings()
    assert s.jwt_secret == "x" * 32
    assert s.openai_api_key == "sk-test"
    assert s.access_token_expire_minutes == 30


def test_cors_origins_default():
    s = Settings(jwt_secret="x" * 32)
    assert "http://localhost:3000" in s.cors_origins
