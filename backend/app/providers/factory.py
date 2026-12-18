"""Swappable LLM provider factory + task-based latency & hybrid routing chains.

Supports Roxa 3.0 task tiers:
- `voice_fast` & `icebreaker` (Live voice interview turns & Wingman openers):
  `MLXProvider(..., enable_thinking=False)` for sub-second TTFT + streaming tokens.
- `lightweight` (Safety/Moderation & Vibe Auto-Tagger):
  `MLXProvider(..., enable_thinking=False, temperature=0.15)` or low-RAM `OllamaProvider`.
- `deep_profile`, `compatibility`, `creative` (Structured Vibe DNA & Compatibility):
  `MLXProvider(..., reasoning_effort="medium")` with `structured.py` Pydantic v2 enforcement.

Fallback chain default:
    `mlx -> openai (gpt-4o-mini) -> anthropic (claude-sonnet-4-5) -> fake`
    (plus `ollama` `llama3.1:8b` option for low-RAM dev mode).
"""
from __future__ import annotations

from collections.abc import Iterator

from app.core.config import Settings
from app.providers.anthropic import AnthropicProvider
from app.providers.base import LLMProvider
from app.providers.fake import FakeProvider
from app.providers.mlx_provider import MLXProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai_provider import OpenAIProvider


def _mlx_tuning_for_task(task: str) -> dict:
    tier = (task or "creative").strip().lower()
    if tier in ("voice_fast", "icebreaker"):
        return {
            "enable_thinking": False,
            "reasoning_effort": None,
            "temperature": 0.45,
            "max_tokens": 768,
        }
    if tier == "lightweight":
        return {
            "enable_thinking": False,
            "reasoning_effort": None,
            "temperature": 0.15,
            "max_tokens": 384,
        }
    # Deep compatibility extraction & post-call Vibe DNA profiling
    return {
        "enable_thinking": None,
        "reasoning_effort": "medium",
        "temperature": 0.3,
        "max_tokens": 2048,
    }


def get_provider(
    name: str,
    settings: Settings,
    *,
    model_override: str | None = None,
    task: str = "creative",
) -> LLMProvider:
    """Build the provider adapter for `name`. Unknown names raise ValueError."""
    key = name.strip().lower()
    if key == "mlx":
        tuning = _mlx_tuning_for_task(task)
        return MLXProvider(
            base_url=settings.mlx_base_url,
            model=model_override or settings.mlx_model,
            api_key=settings.mlx_api_key,
            timeout=settings.mlx_timeout_seconds,
            **tuning,
        )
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
        return OllamaProvider(
            settings.ollama_host,
            model=model_override or settings.ollama_model,
            timeout=25.0,
        )
    if key == "fake":
        return FakeProvider()
    raise ValueError(
        f"Unknown LLM provider '{name}'. "
        "Valid: mlx, openai, anthropic (or claude), ollama, fake."
    )


def provider_chain(settings: Settings) -> list[LLMProvider]:
    """Default/creative provider followed by configured fallbacks, de-duplicated."""
    return provider_chain_for_task(settings, task="creative")


def provider_chain_for_task(
    settings: Settings, task: str = "creative"
) -> list[LLMProvider]:
    """Build ordered provider chain for a task tier with task-tuned MLX latency flags."""
    tier = (task or "creative").strip().lower()
    if tier == "lightweight":
        primary = settings.lightweight_provider or settings.llm_provider or "mlx"
        fallbacks = (
            "fake"
            if primary == "fake" and not settings.lightweight_provider
            else settings.lightweight_fallbacks
        )
        ollama_model = settings.lightweight_ollama_model or settings.ollama_model
    else:
        primary = settings.llm_provider or "mlx"
        fallbacks = settings.llm_fallbacks
        ollama_model = settings.ollama_model

    names = [primary] + [n.strip() for n in fallbacks.split(",") if n.strip()]
    chain: list[LLMProvider] = []
    seen: set[str] = set()
    for name in names:
        norm = name.strip().lower()
        override = ollama_model if norm == "ollama" else None
        provider = get_provider(
            name, settings, model_override=override, task=tier
        )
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


def stream_with_fallback(
    settings: Settings,
    prompt: str,
    system: str | None = None,
    *,
    task: str = "voice_fast",
) -> tuple[Iterator[str], str]:
    """Stream tokens via Router (real SSE on MLX, chunked fallback on cloud/fake)."""
    from app.providers.routing import Router

    return Router(settings).stream(prompt, system=system, task=task)
