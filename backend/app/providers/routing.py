"""Model routing — the named layer between callers and providers.

Callers ask the router for a completion; the router walks the
configured chain (primary first, then fallbacks — provider choice is a
config change, never a code change) and adds three things the raw
chain didn't have:

- **Circuit breaking**: a provider that fails twice in a row is
  skipped for a cooldown that doubles per failure (capped). A 429 /
  rate-limit error opens the breaker immediately — hammering a
  rate-limited API helps nobody. A success resets the count.
- **A token budget**: when ROUTER_TOKEN_BUDGET is set, generation
  stops once the usage tracker (app/usage.py) reaches it. 0 = off.
  The counter is in-memory, so a restart resets it — stated plainly:
  this is a runaway-cost guardrail for a single process, not billing.
- **One visible state**: GET /routing shows the chain, each provider's
  health, and the budget picture.

Health is process-wide (keyed by provider name): a rate limit hit by
one request should cool the provider down for every request.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.core.config import Settings
from app.core.logging_config import get_logger
from app.core.tracing import start_span
from app.providers.base import ProviderError, ProviderNotConfigured
from app.providers.factory import provider_chain_for_task
from app.providers.usage import tracker as usage_tracker

log = get_logger(__name__)

FAILURES_BEFORE_COOLDOWN = 2


def _is_rate_limited(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return ("429" in msg or "rate limit" in msg or "rate_limit" in msg
            or "too many requests" in msg)


@dataclass
class _Health:
    calls: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    cooldown_until: float = 0.0
    last_error: str = ""


@dataclass
class ProviderHealthRegistry:
    _state: dict[str, _Health] = field(default_factory=dict)

    def _get(self, name: str) -> _Health:
        return self._state.setdefault(name, _Health())

    def record_success(self, name: str) -> None:
        health = self._get(name)
        health.calls += 1
        health.consecutive_failures = 0
        health.cooldown_until = 0.0
        health.last_error = ""

    def record_failure(self, name: str, error: str, *,
                       rate_limited: bool, base_seconds: float,
                       max_seconds: float,
                       now: float | None = None) -> None:
        health = self._get(name)
        health.calls += 1
        health.failures += 1
        health.consecutive_failures += 1
        health.last_error = error
        if rate_limited or \
                health.consecutive_failures >= FAILURES_BEFORE_COOLDOWN:
            backoff = base_seconds * (
                2 ** max(0, health.consecutive_failures - 1))
            if rate_limited:
                backoff = max(backoff, base_seconds * 4)
            health.cooldown_until = (now or time.time()) + min(
                backoff, max_seconds)

    def cooldown_remaining(self, name: str,
                           now: float | None = None) -> float:
        health = self._state.get(name)
        if health is None:
            return 0.0
        return max(0.0, health.cooldown_until - (now or time.time()))

    def snapshot(self) -> dict:
        now = time.time()
        return {
            name: {
                "calls": h.calls,
                "failures": h.failures,
                "consecutive_failures": h.consecutive_failures,
                "cooldown_seconds_remaining": round(
                    max(0.0, h.cooldown_until - now), 1),
                "last_error": h.last_error,
            }
            for name, h in sorted(self._state.items())
        }

    def reset(self) -> None:
        self._state.clear()


# Process-wide: health learned by one request protects every request.
health_registry = ProviderHealthRegistry()


class Router:
    """Walks the configured provider chain with circuit breaking and
    a token budget. Same return contract the factory always had:
    (text, provider_name, latency_ms)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _check_budget(self) -> None:
        budget = self.settings.router_token_budget
        if budget <= 0:
            return
        used = sum(bucket["total_tokens"] for bucket in
                   usage_tracker.summary()["providers"].values())
        if used >= budget:
            raise ProviderNotConfigured(
                f"Token budget reached: {used} of {budget} tokens used "
                "(ROUTER_TOKEN_BUDGET). Raise the budget or restart — "
                "the usage counter is in-memory."
            )

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        *,
        task: str = "creative",
    ) -> tuple[str, str, int]:
        chain = provider_chain_for_task(self.settings, task=task)
        with start_span("router.generate", {
            "task": task,
            "chain": [p.name for p in chain],
            "prompt_chars": len(prompt),
        }, settings=self.settings) as rspan:
            self._check_budget()
            errors: list[str] = []
            for provider in chain:
                if not provider.is_configured():
                    msg = f"{provider.name}: not configured (missing key/config)"
                    log.warning("provider skipped: %s", msg)
                    errors.append(msg)
                    continue
                remaining = health_registry.cooldown_remaining(provider.name)
                if remaining > 0:
                    msg = f"{provider.name}: in cooldown ({remaining:.0f}s left)"
                    log.warning("provider skipped: %s", msg)
                    errors.append(msg)
                    continue
                model_name = getattr(provider, "model", "")
                try:
                    with start_span(f"provider.{provider.name}",
                                    {"model": model_name},
                                    settings=self.settings) as pspan:
                        started = time.perf_counter()
                        text = provider.generate(prompt, system=system)
                        latency_ms = round((time.perf_counter() - started) * 1000)
                        pspan.set_output(
                            latency_ms=latency_ms,
                            usage=provider.last_usage,
                            response_chars=len(text),
                        )
                except ProviderError as exc:
                    self._failed(provider.name, exc)
                    errors.append(f"{provider.name}: {exc}")
                    continue
                except Exception as exc:  # a provider bug must degrade
                    self._failed(provider.name, exc)
                    errors.append(f"{provider.name}: unexpected error: {exc}")
                    continue
                health_registry.record_success(provider.name)
                log.info("provider %s answered in %d ms",
                         provider.name, latency_ms)
                usage_tracker.record(provider.name, model_name,
                                     provider.last_usage)
                rspan.set_output(
                    provider=provider.name,
                    latency_ms=latency_ms,
                    skipped_or_failed=errors,
                )
                return text, provider.name, latency_ms
            rspan.set_output(skipped_or_failed=errors)
            raise ProviderNotConfigured(
                "No LLM provider is available. Tried: "
                + "; ".join(errors)
                + ". Run local MLX server (MLX_BASE_URL), set OPENAI_API_KEY / ANTHROPIC_API_KEY, "
                "or run Ollama locally — see .env.example."
            )

    def stream(
        self,
        prompt: str,
        system: str | None = None,
        *,
        task: str = "voice_fast",
    ) -> tuple[Iterator[str], str]:
        """Return `(token_iterator, winning_provider_name)` with circuit-breaker failover."""
        self._check_budget()
        chain = provider_chain_for_task(self.settings, task=task)
        errors: list[str] = []
        for provider in chain:
            if not provider.is_configured():
                errors.append(f"{provider.name}: not configured")
                continue
            remaining = health_registry.cooldown_remaining(provider.name)
            if remaining > 0:
                errors.append(f"{provider.name}: in cooldown ({remaining:.0f}s left)")
                continue
            model_name = getattr(provider, "model", "")
            stream_fn = getattr(provider, "stream", None)
            if callable(stream_fn):
                try:
                    gen = stream_fn(prompt, system=system)
                    first_piece = next(gen, None)

                    def _chained(first: str | None, rest: Iterator[str]) -> Iterator[str]:
                        if first is not None:
                            yield first
                        yield from rest
                        health_registry.record_success(provider.name)
                        usage_tracker.record(
                            provider.name, model_name, provider.last_usage
                        )

                    if first_piece is None:
                        health_registry.record_success(provider.name)
                        return iter(()), provider.name
                    return _chained(first_piece, gen), provider.name
                except Exception as exc:
                    self._failed(provider.name, exc)
                    errors.append(f"{provider.name}: {exc}")
                    continue

            # Non-streaming provider fallback: generate & yield space-preserved word chunks
            try:
                text = provider.generate(prompt, system=system)
                health_registry.record_success(provider.name)
                usage_tracker.record(provider.name, model_name, provider.last_usage)
                words = text.split(" ")

                def _word_stream(parts: list[str]) -> Iterator[str]:
                    for idx, w in enumerate(parts):
                        yield w if idx == 0 else f" {w}"

                return _word_stream(words), provider.name
            except Exception as exc:
                self._failed(provider.name, exc)
                errors.append(f"{provider.name}: {exc}")
                continue

        raise ProviderNotConfigured(
            "No streaming LLM provider available. Tried: " + "; ".join(errors)
        )

    def _failed(self, name: str, exc: BaseException) -> None:
        rate_limited = _is_rate_limited(exc)
        log.warning("provider %s failed%s: %s", name,
                    " (rate limited)" if rate_limited else "", exc)
        health_registry.record_failure(
            name, str(exc), rate_limited=rate_limited,
            base_seconds=self.settings.router_cooldown_seconds,
            max_seconds=self.settings.router_max_cooldown_seconds)
