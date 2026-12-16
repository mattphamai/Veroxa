"""Swappable LLM provider factory + task-based hybrid routing chains.

Supports:
- `creative` / `default` tier (Compatibility & Wingman agents): uses `LLM_PROVIDER` + `LLM_FALLBACKS`.
- `lightweight` tier (Safety/Moderation & basic tagging): defaults to local Ollama
  (`LIGHTWEIGHT_OLLAMA_MODEL`, e.g. `llama3.1:8b` or `qwen2.5:14b`) with automatic
  fallback to configured cloud APIs (`openai`, `anthropic`) if local is unavailable
  or fails Pydantic validation.
"""
from __future__ import annotations

from app.core.config import Settings
from app.providers.anthropic import AnthropicProvider
from app.providers.base import LLMProvider
from app.providers.fake import FakeProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai_provider import OpenAIProvider


def get_provider(
    name: str, settings: Settings, *, model_override: str | None = None
) -> LLMProvider:
    """Build the provider adapter for `name`. Unknown names raise ValueError."""
    key = name.strip().lower()
    if key == "openai":
        return OpenAIProvider(
            settings.openai_api_key,
            model=model_override or settings.openai_model,
            base_url=settings.openai_base_url,
        )
    if key in ("anthropic", "claude"):
        return AnthropicProvider(
            settings.anthropic_api_key,
            model=model_override or settings.anthropic_model,
        )
    if key == "ollama":
        # Shorten local connection/generation timeout to 25s in hybrid routing
        # so unavailable Ollama fails over fast to cloud APIs.
        return OllamaProvider(
            settings.ollama_host,
            model=model_override or settings.ollama_model,
            timeout=25.0,
        )
    if key == "fake":
        return FakeProvider()
    raise ValueError(
        f"Unknown LLM provider '{name}'. "
        "Valid: openai, anthropic (or claude), ollama, fake."
    )


def provider_chain(settings: Settings) -> list[LLMProvider]:
    """Default/creative provider followed by configured fallbacks, de-duplicated."""
    return provider_chain_for_task(settings, task="creative")


def provider_chain_for_task(
    settings: Settings, task: str = "creative"
) -> list[LLMProvider]:
    """Build ordered provider chain for a task tier (`lightweight` vs `creative`)."""
    tier = (task or "creative").strip().lower()
    if tier == "lightweight":
        primary = settings.lightweight_provider or "ollama"
        fallbacks = settings.lightweight_fallbacks
        ollama_model = settings.lightweight_ollama_model or settings.ollama_model
    else:
        primary = settings.llm_provider or "ollama"
        fallbacks = settings.llm_fallbacks
        ollama_model = settings.ollama_model

    names = [primary] + [n.strip() for n in fallbacks.split(",") if n.strip()]
    chain: list[LLMProvider] = []
    seen: set[str] = set()
    for name in names:
        override = ollama_model if name.strip().lower() == "ollama" else None
        provider = get_provider(name, settings, model_override=override)
        key = f"{provider.name}:{getattr(provider, 'model', '')}"
        if key not in seen:
            seen.add(key)
            chain.append(provider)
    return chain


def generate_with_fallback(
    settings: Settings,
    prompt: str,
    system: str | None = None,
    *,
    task: str = "creative",
) -> tuple[str, str, int]:
    """Generate free-form text through the circuit-breaking Router layer."""
    from app.providers.routing import Router

    return Router(settings).generate(prompt, system=system, task=task)
