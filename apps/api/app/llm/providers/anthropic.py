from langchain_anthropic import ChatAnthropic

from app.core.config import Settings, settings
from app.core.crypto import decrypt
from app.models.llm_source import LlmSource


def build(settings: Settings, *, model: str | None = None, **kwargs) -> ChatAnthropic:
    """Settings-based build (env vars). Kept for tests + env-migration seed."""
    return ChatAnthropic(
        model=model or settings.anthropic_default_model,
        api_key=settings.anthropic_api_key,
        base_url=settings.anthropic_base_url,
        streaming=True,
        model_kwargs={"thinking": {"type": "disabled"}},
        **kwargs,
    )


def build_from_source(
    source: LlmSource, *, model: str | None = None, **kwargs,
) -> ChatAnthropic:
    """Source-based build (admin-managed row).

    Same fallback chain as `build`, with the source's own base_url and
    default_model taking precedence over the deployment-wide env defaults.

    Default `thinking={"type": "disabled"}` is sent so reasoning-capable
    Anthropic-protocol models (e.g. MiniMax-M3) skip extended thinking
    by default — users get the final answer directly without paying for
    a hidden reasoning pass. `model_kwargs` is merged last so callers
    can override per-call if they want thinking on.
    """
    return ChatAnthropic(
        model=model or source.default_model or settings.anthropic_default_model,
        api_key=decrypt(source.api_key_enc),
        base_url=source.base_url or settings.anthropic_base_url,
        streaming=True,
        max_retries=0,
        model_kwargs={"thinking": {"type": "disabled"}},
        **kwargs,
    )