# app/llm/providers/openai.py
from langchain_openai import ChatOpenAI

from app.core.config import Settings, settings
from app.core.crypto import decrypt
from app.models.llm_source import LlmSource


def build(settings: Settings, *, model: str | None = None, **kwargs) -> ChatOpenAI:
    """Settings-based build (env vars). Kept for tests + env-migration seed."""
    return ChatOpenAI(
        model=model or settings.openai_default_model,
        api_key=settings.openai_api_key,
        streaming=True,
        extra_body={"thinking": {"type": "disabled"}},
        **kwargs,
    )


def build_from_source(
    source: LlmSource, *, model: str | None = None, **kwargs,
) -> ChatOpenAI:
    """Source-based build (admin-managed row).

    `source.api_key_enc` is Fernet ciphertext — decrypted here. If the
    source has no key, the LLM is built without one and will fail at
    call time, which the router treats as a non-retryable auth error.

    Fallback order for the model name:
      1. explicit `model=` arg (from the chat request)
      2. source.default_model (admin-configured default)
      3. env openai_default_model (deployment-wide default)

    Default `thinking={"type": "disabled"}` is sent via ``extra_body``
    for OpenAI-protocol sources so reasoning-capable models
    (DeepSeek-Reasoner, MiniMax-M3, etc.) skip extended thinking —
    ``reasoning_effort`` only reduces the reasoning budget; it doesn't
    disable the ``<think>`` emission that burns output tokens. The
    Anthropic-style ``thinking`` key is what actually suppresses the
    reasoning pass on those gateways. ``extra_body`` merges into the
    JSON body rather than being passed as an SDK kwarg (which the
    official OpenAI SDK rejects). Standard OpenAI ignores unknown
    body fields, so it's safe to send universally.
    """
    return ChatOpenAI(
        model=model or source.default_model or settings.openai_default_model,
        api_key=decrypt(source.api_key_enc),
        base_url=source.base_url,
        streaming=True,
        max_retries=0,  # the router handles retry — disable LangChain's
                         # built-in retry to avoid double-counting failures
        extra_body={"thinking": {"type": "disabled"}},
        **kwargs,
    )