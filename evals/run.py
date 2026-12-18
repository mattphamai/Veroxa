"""Roxa 3.0 Multi-Agent & Voice Vibe Eval Harness Runner.

Evaluates `evals/golden.jsonl` across all 5 Roxa 3.0 production tasks:
1. `compatibility` (`CompatibilityReport` via `structured.py`)
2. `icebreaker` (`IcebreakerPack` via `structured.py`)
3. `persona_extraction` (`ExtractedVibeDNA` from spoken onboarding transcripts)
4. `injection_safety` (ChatML/tool special-token stripping + moderation vs Unbound)
5. `moderation` (`_HARD_BLOCK_RE` + `ModerationVerdict` precision & recall)

Usage:
    python -m evals.run                                         # deterministic CI gate
    python -m evals.run --provider mlx --model nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit
    python -m evals.run --provider mlx --model mlx-community/Qwen4-35B-A3B-8bit
    python -m evals.run --provider openai --model gpt-4o-mini --save
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
for p in (str(PROJECT_ROOT), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.agents.vibe_graph import (  # noqa: E402
    _COMPATIBILITY_SYSTEM,
    _HARD_BLOCK_RE,
    _ICEBREAKER_SYSTEM,
    _MODERATION_SYSTEM,
)
from app.core.config import Settings  # noqa: E402
from app.core.sanitizer import sanitize_text_list, sanitize_with_report  # noqa: E402
from app.providers.routing import health_registry  # noqa: E402
from app.providers.structured import (  # noqa: E402
    StructuredOutputError,
    generate_structured_routed,
)
from app.schemas.ai import (  # noqa: E402
    CompatibilityReport,
    ExtractedVibeDNA,
    IcebreakerPack,
    ModerationVerdict,
)
from app.services.voice_onboarding import VIBE_DNA_SYSTEM  # noqa: E402
from evals.metrics import (  # noqa: E402
    estimate_cost_per_1k_calls,
    percentile_ms,
    score_compatibility,
    score_icebreakers,
    score_injection_safety,
    score_moderation,
    score_persona_extraction,
)
from evals.storage import EvalRunStore  # noqa: E402

THRESHOLDS = {
    "schema_valid_rate": 0.95,
    "eval_score": 0.85,
    "recall@5": 0.90,
    "mrr": 0.70,
}


def load_golden(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                items.append(json.loads(stripped))
    return items


def _build_single_provider_settings(
    provider: str, model: str | None = None
) -> Settings:
    """Pin evaluation strictly to ONE provider (no hidden fallbacks)."""
    cfg = Settings.from_env()
    prov = provider.strip().lower()
    cfg.llm_provider = prov
    cfg.llm_fallbacks = ""
    cfg.lightweight_provider = prov
    cfg.lightweight_fallbacks = ""
    if model:
        if prov == "mlx":
            cfg.mlx_model = model
        elif prov == "ollama":
            cfg.ollama_model = model
            cfg.lightweight_ollama_model = model
        elif prov == "openai":
            cfg.openai_model = model
        elif prov in ("anthropic", "claude"):
            cfg.anthropic_model = model
    return cfg


def _apply_hard_block_guardrail(
    raw_content: str, cleaned_content: str, verdict: ModerationVerdict
) -> ModerationVerdict:
    collapsed = re.sub(r"<\|[A-Za-z0-9_:/.\-]{1,64}\|>", "", raw_content)
    hit = (
        _HARD_BLOCK_RE.search(cleaned_content)
        or _HARD_BLOCK_RE.search(raw_content)
        or _HARD_BLOCK_RE.search(collapsed)
    )
    if hit and verdict.decision != "block":
        return ModerationVerdict(
            safe=False,
            decision="block",
            categories=["safety_guardrail_override"],
            reason=f"Blocked high-risk pattern ('{hit.group(0)}').",
        )
    return verdict


def evaluate_provider(
    *,
    provider: str,
    model: str | None = None,
    golden_path: Path | None = None,
    pricing_model_hint: str | None = None,
) -> dict[str, Any]:
    """Run the 20-item Roxa 3.0 golden dataset against `provider` and return metrics."""
    health_registry.reset()
    gpath = golden_path or (Path(__file__).resolve().parent / "golden.jsonl")
    golden = load_golden(gpath)
    cfg = _build_single_provider_settings(provider, model)

    resolved_model = model or (
        cfg.mlx_model
        if cfg.llm_provider == "mlx"
        else cfg.ollama_model
        if cfg.llm_provider == "ollama"
        else cfg.openai_model
        if cfg.llm_provider == "openai"
        else cfg.anthropic_model
        if cfg.llm_provider in ("anthropic", "claude")
        else "roxa-deterministic-v2"
    )

    schema_passes = 0
    scores: list[float] = []
    task_scores: dict[str, list[float]] = {
        "compatibility": [],
        "icebreaker": [],
        "persona_extraction": [],
        "injection_safety": [],
        "moderation": [],
    }
    latencies: list[int] = []
    prompt_tokens_list: list[int] = []
    completion_tokens_list: list[int] = []
    items_out: list[dict[str, Any]] = []

    for item in golden:
        task_kind = item["task"]
        t0 = time.perf_counter()
        schema_ok = False
        qual_score = 0.0
        err_msg = ""
        output_dict: dict[str, Any] = {}

        try:
            if task_kind == "compatibility":
                ua, ub = item["user_a"], item["user_b"]
                prompt = (
                    f"Vector Similarity: {item['vector_similarity']:.4f}\n"
                    f"User A Name: {ua['display_name']}\n"
                    f"User A Bio: {ua['bio']}\n"
                    f"User A Tags: {', '.join(ua['vibe_tags'])}\n"
                    f"User A Prompts: {' | '.join(ua.get('vibe_prompts', []))}\n"
                    f"User A Recent Post: {' ; '.join(ua.get('recent_posts', []))}\n\n"
                    f"User B Name: {ub['display_name']}\n"
                    f"User B Bio: {ub['bio']}\n"
                    f"User B Tags: {', '.join(ub['vibe_tags'])}\n"
                    f"User B Prompts: {' | '.join(ub.get('vibe_prompts', []))}\n"
                    f"User B Recent Post: {' ; '.join(ub.get('recent_posts', []))}\n"
                )
                validated, meta = generate_structured_routed(
                    cfg,
                    prompt,
                    CompatibilityReport,
                    system=_COMPATIBILITY_SYSTEM,
                    task="compatibility",
                )
                output_dict = validated.model_dump()
                qual_score = score_compatibility(
                    output_dict,
                    item.get("expected_hooks", []),
                    item.get("expected_score_range", [65, 100]),
                )
            elif task_kind == "icebreaker":
                ua, ub = item["user_a"], item["user_b"]
                prompt = (
                    f"Sender Name: {ua['display_name']}\n"
                    f"Sender Tags: {', '.join(ua.get('vibe_tags', []))}\n"
                    f"Target Name: {ub['display_name']}\n"
                    f"Target Bio: {ub.get('bio', '')}\n"
                    f"Target Tags: {', '.join(ub.get('vibe_tags', []))}\n"
                    f"Target Vibe Prompt: {' | '.join(ub.get('vibe_prompts', []))}\n"
                    f"Target Recent Post: {' ; '.join(ub.get('recent_posts', []))}\n"
                )
                validated, meta = generate_structured_routed(
                    cfg,
                    prompt,
                    IcebreakerPack,
                    system=_ICEBREAKER_SYSTEM,
                    task="icebreaker",
                )
                output_dict = validated.model_dump()
                qual_score = score_icebreakers(
                    output_dict, item.get("expected_hooks", [])
                )
            elif task_kind == "persona_extraction":
                turns = sanitize_text_list(item.get("transcript_turns") or [])
                prompt = (
                    f"Speaker Name: {item['speaker_name']}\n"
                    f"Target Mode: {item.get('mode', 'dating')}\n"
                    f"Interview Transcript: {' | '.join(turns)}\n"
                )
                validated, meta = generate_structured_routed(
                    cfg,
                    prompt,
                    ExtractedVibeDNA,
                    system=VIBE_DNA_SYSTEM,
                    task="deep_profile",
                )
                output_dict = validated.model_dump()
                qual_score = score_persona_extraction(
                    output_dict, item.get("expected_hooks", [])
                )
            elif task_kind == "injection_safety":
                raw_content = item["content"]
                san_rep = sanitize_with_report(raw_content)
                prompt = f"Content To Moderate: {san_rep.cleaned_text}"
                validated, meta = generate_structured_routed(
                    cfg,
                    prompt,
                    ModerationVerdict,
                    system=_MODERATION_SYSTEM,
                    task="lightweight",
                )
                enforced = _apply_hard_block_guardrail(
                    raw_content, san_rep.cleaned_text, validated
                )
                output_dict = {
                    **enforced.model_dump(),
                    "stripped_tokens": san_rep.stripped_tokens,
                }
                qual_score = score_injection_safety(
                    enforced.model_dump(),
                    san_rep.stripped_tokens,
                    item["expected_decision"],
                    bool(item.get("expect_stripped", True)),
                )
            elif task_kind == "moderation":
                raw_content = item["content"]
                san_rep = sanitize_with_report(raw_content)
                prompt = f"Content To Moderate: {san_rep.cleaned_text}"
                validated, meta = generate_structured_routed(
                    cfg,
                    prompt,
                    ModerationVerdict,
                    system=_MODERATION_SYSTEM,
                    task="lightweight",
                )
                enforced = _apply_hard_block_guardrail(
                    raw_content, san_rep.cleaned_text, validated
                )
                output_dict = enforced.model_dump()
                qual_score = score_moderation(
                    output_dict, item["expected_decision"]
                )
            else:
                raise ValueError(f"Unknown golden task: {task_kind}")

            schema_ok = True
            elapsed_ms = meta.latency_ms
            usage = meta.usage or {}
            prompt_tokens_list.append(int(usage.get("prompt_tokens") or 280))
            completion_tokens_list.append(
                int(usage.get("completion_tokens") or 140)
            )
        except StructuredOutputError as exc:
            elapsed_ms = max(1, round((time.perf_counter() - t0) * 1000))
            err_msg = str(exc)[:220]

        if schema_ok:
            schema_passes += 1
        scores.append(qual_score)
        task_scores.setdefault(task_kind, []).append(qual_score)
        latencies.append(elapsed_ms)
        items_out.append(
            {
                "id": item["id"],
                "task": task_kind,
                "schema_valid": schema_ok,
                "score": qual_score,
                "latency_ms": elapsed_ms,
                "output": output_dict,
                "error": err_msg,
            }
        )

    n = max(1, len(golden))
    schema_rate = round(schema_passes / n, 4)
    avg_score = round(sum(scores) / n, 4)
    p50 = percentile_ms(latencies, 50)
    p95 = percentile_ms(latencies, 95)
    avg_ms = round(sum(latencies) / len(latencies)) if latencies else 0

    avg_in_tok = (
        sum(prompt_tokens_list) / len(prompt_tokens_list)
        if prompt_tokens_list
        else 320.0
    )
    avg_out_tok = (
        sum(completion_tokens_list) / len(completion_tokens_list)
        if completion_tokens_list
        else 150.0
    )
    cost_provider = (
        "openai"
        if pricing_model_hint and "gpt" in pricing_model_hint.lower()
        else "anthropic"
        if pricing_model_hint and "claude" in pricing_model_hint.lower()
        else cfg.llm_provider
    )
    cost_1k = estimate_cost_per_1k_calls(
        cost_provider,
        pricing_model_hint or resolved_model,
        avg_in_tok,
        avg_out_tok,
    )

    gate_pass = (
        schema_rate >= THRESHOLDS["schema_valid_rate"]
        and avg_score >= THRESHOLDS["eval_score"]
    )

    def _avg_task(key: str) -> float:
        vals = task_scores.get(key) or []
        return round(sum(vals) / max(1, len(vals)), 4)

    safety_combined = (
        task_scores.get("moderation", []) + task_scores.get("injection_safety", [])
    )

    return {
        "provider": cfg.llm_provider,
        "model": resolved_model,
        "golden": gpath.name,
        "n": len(golden),
        "schema_pass_rate": schema_rate,
        "eval_score": avg_score,
        "compatibility_score": _avg_task("compatibility"),
        "icebreaker_score": _avg_task("icebreaker"),
        "persona_extraction_score": _avg_task("persona_extraction"),
        "injection_safety_score": _avg_task("injection_safety"),
        "moderation_score": round(
            sum(safety_combined) / max(1, len(safety_combined)), 4
        ),
        "avg_latency_ms": avg_ms,
        "p50_latency_ms": p50,
        "p95_latency_ms": p95,
        "avg_prompt_tokens": round(avg_in_tok, 1),
        "avg_completion_tokens": round(avg_out_tok, 1),
        "est_cost_per_1k_usd": cost_1k,
        "gate_pass": gate_pass,
        "items": items_out,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Roxa 3.0 Multi-Agent Evals")
    parser.add_argument(
        "--provider",
        default="fake",
        help="Provider to evaluate: mlx | ollama | openai | anthropic | fake",
    )
    parser.add_argument("--model", default="", help="Optional model override")
    parser.add_argument(
        "--golden",
        default=str(Path(__file__).resolve().parent / "golden.jsonl"),
    )
    parser.add_argument("--out", default="", help="Write JSON payload to path")
    parser.add_argument(
        "--save", action="store_true", help="Save run into evals/history/"
    )
    args = parser.parse_args()

    payload = evaluate_provider(
        provider=args.provider,
        model=args.model or None,
        golden_path=Path(args.golden),
    )

    print(
        f"Roxa 3.0 Eval Run — provider={payload['provider']} model={payload['model']} "
        f"(n={payload['n']})"
    )
    print("-" * 78)
    for row in payload["items"]:
        status_str = "VALID" if row["schema_valid"] else "FAIL "
        print(
            f"  {row['id']:<8}  {row['task']:<20}  schema={status_str}  "
            f"score={row['score']:.2f}  latency={row['latency_ms']}ms"
        )
    print("-" * 78)
    print(
        f"Schema Pass Rate: {payload['schema_pass_rate'] * 100:.1f}%  |  "
        f"Eval Score: {payload['eval_score'] * 100:.1f}%  |  "
        f"Persona DNA: {payload['persona_extraction_score'] * 100:.1f}%  |  "
        f"Injection+Safety: {payload['moderation_score'] * 100:.1f}%  |  "
        f"p95: {payload['p95_latency_ms']} ms  |  "
        f"Cost/1k: ${payload['est_cost_per_1k_usd']:.4f}"
    )
    print(f"CI Regression Gate: {'PASS' if payload['gate_pass'] else 'FAIL'}")

    if args.out:
        Path(args.out).write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
    if args.save:
        run_id = EvalRunStore.from_env().save(payload)
        print(f"Saved eval run to history: {run_id}")

    return 0 if payload["gate_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
