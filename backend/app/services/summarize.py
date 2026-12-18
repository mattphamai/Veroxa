"""Chat & Hangout Thread Catch-Up Summarizer.

Adapted from legacy Roxa `app/summarize.py` so users entering a lively chat
or local hangout thread can generate a crisp vibe & logistics recap.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings
from app.core.sanitizer import sanitize_text_list
from app.core.tracing import start_span
from app.providers.base import ProviderError
from app.providers.factory import generate_with_fallback

_SYSTEM = (
    "You are Roxa's Vibe Recap assistant. Summarize a dating or hangout chat "
    "thread in 2-3 punchy, natural bullet points highlighting shared energy, "
    "inside jokes, and any concrete hangout plans (time/spot). Never be corny."
)


@dataclass
class RecapResult:
    summary: str
    provider: str
    message_count: int
    latency_ms: int


def summarize_chat_thread(settings: Settings, messages: list[str]) -> RecapResult:
    """Summarize a list of formatted chat messages with graceful deterministic fallback."""
    with start_span(
        "chat.summarize", {"message_count": len(messages)}, settings=settings
    ) as span:
        if not messages:
            return RecapResult(
                summary="No messages yet — break the ice with a specific callback to their vibe prompts.",
                provider="builtin",
                message_count=0,
                latency_ms=0,
            )
        joined = "\n".join(sanitize_text_list(messages[-30:]))
        prompt = f"Recap this Roxa chat thread in 2-3 concise bullets:\n\n{joined}"
        try:
            text, provider, latency = generate_with_fallback(
                settings, prompt, system=_SYSTEM
            )
            # If the offline fake provider returned its default KB fallback line, produce a clean deterministic recap
            if "knowledge base" in text.lower():
                raise ProviderError("FakeProvider RAG fallback")
            span.set_output(provider=provider, latency_ms=latency)
            return RecapResult(text, provider, len(messages), latency)
        except ProviderError:
            latest = messages[-1][:140]
            preview = (
                f"• {len(messages)} messages exchanged so far with strong momentum.\n"
                f"• Latest note: \"{latest}\"\n"
                "• Next move: lock in a specific spot & time while the vibe is warm."
            )
            span.set_output(provider="deterministic-fallback", latency_ms=1)
            return RecapResult(preview, "deterministic-fallback", len(messages), 1)
