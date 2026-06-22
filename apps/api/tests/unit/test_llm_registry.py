# tests/unit/test_llm_registry.py
import pytest
from app.llm.registry import LLMRegistry, UnknownProviderError


def test_registry_lists_enabled_providers(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    import importlib, app.core.config as cfg
    importlib.reload(cfg)
    reg = LLMRegistry(cfg.get_settings())
    assert "openai" in reg.available_providers()


def test_registry_unknown_provider_raises(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    import importlib, app.core.config as cfg
    importlib.reload(cfg)
    reg = LLMRegistry(cfg.get_settings())
    with pytest.raises(UnknownProviderError):
        reg.build("nope", model="x")


def test_registry_builds_openai(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a" * 32)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    import importlib, app.core.config as cfg
    importlib.reload(cfg)
    reg = LLMRegistry(cfg.get_settings())
    llm = reg.build("openai", model="gpt-4o-mini")
    assert llm is not None
