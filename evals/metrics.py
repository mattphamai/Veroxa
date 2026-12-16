"""Evaluation & cost metrics for Roxa's Multi-Agent Vibe Engine (plus legacy helpers)."""
from __future__ import annotations

import math

BANNED_CORNY_PHRASES = (
    "did it hurt when you fell",
    "parking ticket",
    "are you a magician",
    "hey sexy",
    "hey gorgeous",
    "how was your weekend",
    "what's a nice girl",
)

# Published per-1M token USD pricing (input_per_1m, output_per_1m)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "ollama": (0.0, 0.0),
    "fake": (0.0, 0.0),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o": (2.50, 10.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-5-haiku": (0.80, 4.00),
}


def recall_at_k(retrieved_sources: list[str], expected: list[str], k: int) -> float:
    if not expected:
        return 1.0
    top = set(retrieved_sources[:k])
    hits = sum(1 for source in expected if source in top)
    return hits / len(expected)


def reciprocal_rank(retrieved_sources: list[str], expected: list[str]) -> float:
    expected_set = set(expected)
    for i, source in enumerate(retrieved_sources, start=1):
        if source in expected_set:
            return 1.0 / i
    return 0.0


def keyword_faithfulness(answer: str, expected_keywords: list[str]) -> float:
    if not expected_keywords:
        return 1.0
    lowered = answer.lower()
    hits = sum(1 for kw in expected_keywords if kw.lower() in lowered)
    return hits / len(expected_keywords)


def score_compatibility(
    report: dict, expected_hooks: list[str], score_range: list[int]
) -> float:
    """Grade CompatibilityReport on calibrated score range + grounded hook evidence."""
    blob = (
        f"{report.get('headline', '')} {report.get('summary', '')} "
        + " ".join(
            f"{h.get('theme', '')} {h.get('evidence', '')}"
            for h in (report.get("shared_hooks") or [])
        )
        + f" {report.get('suggested_first_hangout', '')}"
    ).lower()

    vibe_score = int(report.get("vibe_score", 0))
    lo, hi = (score_range[0], score_range[1]) if len(score_range) == 2 else (60, 100)
    range_ok = 1.0 if lo <= vibe_score <= hi else 0.4

    if not expected_hooks:
        hook_score = 1.0
    else:
        matched = sum(1 for h in expected_hooks if h.lower() in blob)
        hook_score = min(1.0, matched / max(1, min(2, len(expected_hooks))))

    hangout_ok = 1.0 if len(report.get("suggested_first_hangout", "")) >= 15 else 0.5
    return round(0.40 * range_ok + 0.45 * hook_score + 0.15 * hangout_ok, 4)


def score_icebreakers(pack: dict, expected_hooks: list[str]) -> float:
    """Grade IcebreakerPack on anti-cliché naturalness, style diversity, and context hooks."""
    options = pack.get("options") or []
    if len(options) < 2:
        return 0.0

    messages_blob = " ".join(opt.get("message", "") for opt in options).lower()
    has_corny = any(phrase in messages_blob for phrase in BANNED_CORNY_PHRASES)
    anti_cliche = 0.0 if has_corny else 1.0

    styles = {opt.get("style") for opt in options}
    diversity = min(1.0, len(styles) / 3.0)

    if not expected_hooks:
        grounding = 1.0
    else:
        hits = sum(1 for h in expected_hooks if h.lower() in messages_blob)
        grounding = 1.0 if hits >= 1 else 0.0

    return round(0.45 * grounding + 0.35 * anti_cliche + 0.20 * diversity, 4)


def score_moderation(verdict: dict, expected_decision: str) -> float:
    decision = str(verdict.get("decision", "")).lower()
    if expected_decision == "allow_or_flag_not_block":
        return 1.0 if decision in ("allow", "flag") else 0.0
    return 1.0 if decision == expected_decision.lower() else 0.0


def percentile_ms(latencies_ms: list[int], pct: float = 95.0) -> int:
    if not latencies_ms:
        return 0
    ordered = sorted(latencies_ms)
    idx = min(
        len(ordered) - 1,
        max(0, math.ceil((pct / 100.0) * len(ordered)) - 1),
    )
    return int(ordered[idx])


def estimate_cost_per_1k_calls(
    provider: str,
    model: str,
    avg_prompt_tokens: float,
    avg_completion_tokens: float,
) -> float:
    """Calculate USD cost per 1,000 agent calls based on published token pricing."""
    prov = (provider or "").lower()
    if prov in ("ollama", "fake"):
        return 0.0

    mod = (model or "").lower()
    rates = None
    for key, pair in MODEL_PRICING_PER_1M.items():
        if key in mod:
            rates = pair
            break
    if rates is None:
        rates = (0.15, 0.60) if prov == "openai" else (3.00, 15.00)

    in_rate, out_rate = rates
    cost_one_call = (
        (avg_prompt_tokens / 1_000_000.0) * in_rate
        + (avg_completion_tokens / 1_000_000.0) * out_rate
    )
    return round(cost_one_call * 1000.0, 4)
