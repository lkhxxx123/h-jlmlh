from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import Settings
from app.models.llm_source import LlmSource


class UnknownProviderError(Exception): ...


class LLMRegistry:
    """Build chat models from either env settings (legacy path) or
    admin-managed LlmSource rows (new path).

    `build()` is unchanged — it reads API keys from settings.* and is
    used by the integration test (which patches it) and by the
    env-to-DB migration seed. The new `build_from_source()` is what the
    chat pipeline's LLMRouter actually calls."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._builders = {
            "openai": self._build_openai,
            "anthropic": self._build_anthropic,
        }

    def available_providers(self) -> list[str]:
        enabled = set(self._settings.enabled_providers)
        return sorted([p for p in self._builders.keys() if p in enabled])

    def build(self, provider: str, *, model: str | None = None, **kwargs) -> BaseChatModel:
        if provider not in self._builders:
            raise UnknownProviderError(provider)
        if provider not in self._settings.enabled_providers:
            raise UnknownProviderError(f"{provider} not configured")
        return self._builders[provider](model=model, **kwargs)

    def build_from_source(
        self, source: LlmSource, *, model: str | None = None, **kwargs,
    ) -> BaseChatModel:
        """Build from an admin-managed source row. Decrypts the API key
        from `source.api_key_enc` and respects the row's base_url /
        default_model overrides."""
        if source.provider == "openai":
            from app.llm.providers import openai as openai_provider
            return openai_provider.build_from_source(source, model=model, **kwargs)
        if source.provider == "anthropic":
            from app.llm.providers import anthropic as anthropic_provider
            return anthropic_provider.build_from_source(source, model=model, **kwargs)
        raise UnknownProviderError(source.provider)

    def _build_openai(self, *, model: str | None, **kwargs) -> BaseChatModel:
        from app.llm.providers import openai as openai_provider
        return openai_provider.build(self._settings, model=model, **kwargs)

    def _build_anthropic(self, *, model: str | None, **kwargs) -> BaseChatModel:
        from app.llm.providers import anthropic as anthropic_provider
        return anthropic_provider.build(self._settings, model=model, **kwargs)