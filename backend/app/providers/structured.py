"""Task-routed Pydantic v2 structured output engine with cross-provider fallback.

Walks the task's provider chain (e.g., local Ollama `llama3.1:8b` -> OpenAI ->
Anthropic for `task="lightweight"`):
1. Injects the Pydantic v2 JSON Schema into the prompt.
2. Retries once on the same provider with validation error feedback if JSON or
   schema validation fails.
3. Automatically falls back to the next configured cloud provider if the local
   model is unreachable (`ProviderError`) OR fails Pydantic validation after
   retries!
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.logging_config import get_logger
from app.core.sanitizer import sanitize_user_text
from app.core.tracing import start_span
from app.providers.base import ProviderError
from app.providers.factory import provider_chain_for_task
from app.providers.routing import _is_rate_limited, health_registry
from app.providers.usage import tracker as usage_tracker

log = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)


class StructuredOutputError(ProviderError):
    """All providers in the chain failed to produce schema-valid output."""


@dataclass
class StructuredCallMeta:
    provider: str
    model: str
    task: str
    latency_ms: int
    attempts: int
    fallback_used: bool
    failed_attempts: list[str] = field(default_factory=list)
    usage: dict | None = None


def _extract_json(text: str) -> str:
    """Pull the outermost JSON object out of a model response (fence/prose tolerant)."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON object found in the response")
    return text[start : end + 1]


def generate_structured_routed(
    settings: Settings,
    prompt: str,
    schema: type[T],
    *,
    system: str | None = None,
    task: str = "creative",
    max_attempts_per_provider: int = 2,
) -> tuple[T, StructuredCallMeta]:
    """Generate and validate `schema` across the task's hybrid provider chain."""
    chain = provider_chain_for_task(settings, task=task)
    chain_labels = [
        f"{p.name}:{getattr(p, 'model', 'default')}" for p in chain
    ]

    with start_span(
        "structured.generate",
        {
            "schema": schema.__name__,
            "task": task,
            "chain": ",".join(chain_labels),
        },
        settings=settings,
    ) as span:
        safe_prompt = sanitize_user_text(prompt)
        schema_json = json.dumps(schema.model_json_schema())
        full_prompt = (
            f"/* SCHEMA_NAME: {schema.__name__} */\n"
            f"{safe_prompt}\n\n"
            "Respond with a single valid JSON object matching this exact JSON "
            f"schema — no prose, no markdown code fences:\n{schema_json}"
        )

        failed_attempts: list[str] = []
        total_attempts = 0
        overall_start = time.perf_counter()

        for provider_idx, provider in enumerate(chain):
            model_name = getattr(provider, "model", "builtin")
            label = f"{provider.name}({model_name})"

            if not provider.is_configured():
                failed_attempts.append(f"{label}: unconfigured")
                continue

            cooldown = health_registry.cooldown_remaining(provider.name)
            if cooldown > 0:
                failed_attempts.append(
                    f"{label}: cooldown ({cooldown:.0f}s remaining)"
                )
                continue

            attempt_prompt = full_prompt
            for attempt in range(1, max(1, max_attempts_per_provider) + 1):
                total_attempts += 1
                try:
                    with start_span(
                        f"provider.{provider.name}",
                        {
                            "model": model_name,
                            "schema": schema.__name__,
                            "attempt": attempt,
                        },
                        settings=settings,
                    ) as pspan:
                        call_start = time.perf_counter()
                        raw_text = provider.generate(
                            attempt_prompt, system=system
                        )
                        call_ms = round(
                            (time.perf_counter() - call_start) * 1000
                        )
                        pspan.set_output(
                            latency_ms=call_ms,
                            usage=provider.last_usage,
                            response_chars=len(raw_text),
                        )
                except Exception as exc:
                    rate_limited = _is_rate_limited(exc)
                    health_registry.record_failure(
                        provider.name,
                        str(exc),
                        rate_limited=rate_limited,
                        base_seconds=settings.router_cooldown_seconds,
                        max_seconds=settings.router_max_cooldown_seconds,
                    )
                    reason = f"{label}: provider_error ({str(exc)[:140]})"
                    log.warning("Hybrid router fallback triggered — %s", reason)
                    failed_attempts.append(reason)
                    break  # Move immediately to next cloud/fallback provider!

                health_registry.record_success(provider.name)
                usage_tracker.record(
                    provider.name, model_name, provider.last_usage
                )

                try:
                    parsed = json.loads(_extract_json(raw_text))
                    validated = schema.model_validate(parsed)
                    total_ms = round(
                        (time.perf_counter() - overall_start) * 1000
                    )
                    fallback_used = provider_idx > 0 or bool(failed_attempts)
                    meta = StructuredCallMeta(
                        provider=provider.name,
                        model=model_name,
                        task=task,
                        latency_ms=max(1, total_ms),
                        attempts=total_attempts,
                        fallback_used=fallback_used,
                        failed_attempts=failed_attempts,
                        usage=provider.last_usage,
                    )
                    span.set_output(
                        provider=provider.name,
                        model=model_name,
                        latency_ms=meta.latency_ms,
                        attempts=total_attempts,
                        fallback_used=fallback_used,
                    )
                    return validated, meta
                except (ValueError, ValidationError) as val_exc:
                    err_summary = str(val_exc).replace("\n", " ")[:180]
                    log.warning(
                        "Structured output failed Pydantic validation (%s, attempt %d/%d): %s",
                        label,
                        attempt,
                        max_attempts_per_provider,
                        err_summary,
                    )
                    if attempt < max_attempts_per_provider:
                        attempt_prompt = (
                            f"{full_prompt}\n\nYour previous JSON failed Pydantic "
                            f"validation: {err_summary}\n"
                            "Return ONLY the corrected JSON object."
                        )
                    else:
                        failed_attempts.append(
                            f"{label}: pydantic_validation_failed ({err_summary})"
                        )
                        log.warning(
                            "Provider %s exhausted Pydantic retries; cascading to next provider.",
                            label,
                        )

        span.set_output(failed_attempts=failed_attempts)
        raise StructuredOutputError(
            f"Could not produce valid {schema.__name__} across chain "
            f"[{', '.join(chain_labels)}]. Failures: {'; '.join(failed_attempts)}"
        )


def generate_structured(
    settings: Settings,
    prompt: str,
    schema: type[T],
    system: str | None = None,
    max_attempts: int = 2,
    *,
    task: str = "creative",
) -> tuple[T, str]:
    """Compatibility wrapper returning (validated_model, provider_name)."""
    validated, meta = generate_structured_routed(
        settings,
        prompt,
        schema,
        system=system,
        task=task,
        max_attempts_per_provider=max_attempts,
    )
    return validated, meta.provider
