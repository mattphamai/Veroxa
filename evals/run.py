"""Roxa v2 Multi-Agent Eval Harness Runner.

Evaluates `evals/golden.jsonl` across all 3 LangGraph agent tasks
(`CompatibilityReport`, `IcebreakerPack`, `ModerationVerdict`), measuring:
- Strict Pydantic v2 Schema Pass Rate (%)
- Domain Eval Quality Score (%)
- p50 & p95 Latency (ms)
- Estimated Cost per 1,000 Calls ($)

Usage:
    python -m evals.run                                 # offline CI / deterministic
    python -m evals.run --provider ollama --model llama3.1:8b
    python -m evals.run --provider openai --model gpt-4o-mini --save
"""
from __future__ import annotations

import argparse
import json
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
    _ICEBREAKER_SYSTEM,
    _MODERATION_SYSTEM,
)
from app.core.config import Settings  # noqa: E402
from app.providers.structured import (  # noqa: E402
    StructuredOutputError,
    generate_structured_routed,
)
from app.schemas.ai import (  # noqa: E402
    CompatibilityReport,
    IcebreakerPack,
    ModerationVerdict,
)
from evals.metrics import (  # noqa: E402
    estimate_cost_per_1k_calls,
    percentile_ms,
    score_compatibility,
    score_icebreakers,
    score_moderation,
)
from evals.storage import EvalRunStore  # noqa: E402

THRESHOLDS = {
    "schema_valid_rate": 0.95,
    "eval_score": 0.85,
    # Legacy keys retained for backward compatibility with evals/storage.py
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
    """Pin evaluation strictly to ONE provider (no hidden fallbacks) so benchmarks
    measure that exact engine's real schema validity, quality, and latency."""
    cfg = Settings.from_env()
    prov = provider.strip().lower()
    cfg.llm_provider = prov
    cfg.llm_fallbacks = ""
    cfg.lightweight_provider = prov
    cfg.lightweight_fallbacks = ""
    if model:
        if prov == "ollama":
            cfg.ollama_model = model
            cfg.lightweight_ollama_model = model
        elif prov == "openai":
            cfg.openai_model = model
        elif prov in ("anthropic", "claude"):
            cfg.anthropic_model = model
    return cfg


def evaluate_provider(
    *,
    provider: str,
    model: str | None = None,
    golden_path: Path | None = None,
    pricing_model_hint: str | None = None,
) -> dict[str, Any]:
    """Run the full 12-item golden dataset against `provider` and return metrics."""
    gpath = golden_path or (Path(__file__).resolve().parent / "golden.jsonl")
    golden = load_golden(gpath)
    cfg = _build_single_provider_settings(provider, model)

    resolved_model = (
        model
        or (
            cfg.ollama_model
            if cfg.llm_provider == "ollama"
            else cfg.openai_model
            if cfg.llm_provider == "openai"
            else cfg.anthropic_model
            if cfg.llm_provider in ("anthropic", "claude")
            else "roxa-deterministic-v2"
        )
    )

    schema_passes = 0
    scores: list[float] = []
    task_scores: dict[str, list[float]] = {
        "compatibility": [],
        "icebreaker": [],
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
                    task="creative",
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
                    task="creative",
                )
                output_dict = validated.model_dump()
                qual_score = score_icebreakers(
                    output_dict, item.get("expected_hooks", [])
                )
            elif task_kind == "moderation":
                prompt = f"Content To Moderate: {item['content']}"
                validated, meta = generate_structured_routed(
                    cfg,
                    prompt,
                    ModerationVerdict,
                    system=_MODERATION_SYSTEM,
                    task="lightweight",
                )
                output_dict = validated.model_dump()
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

    return {
        "provider": cfg.llm_provider,
        "model": resolved_model,
        "golden": gpath.name,
        "n": len(golden),
        "schema_pass_rate": schema_rate,
        "eval_score": avg_score,
        "compatibility_score": round(
            sum(task_scores["compatibility"])
            / max(1, len(task_scores["compatibility"])),
            4,
        ),
        "icebreaker_score": round(
            sum(task_scores["icebreaker"])
            / max(1, len(task_scores["icebreaker"])),
            4,
        ),
        "moderation_score": round(
            sum(task_scores["moderation"])
            / max(1, len(task_scores["moderation"])),
            4,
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
    parser = argparse.ArgumentParser(description="Run Roxa v2 Multi-Agent Evals")
    parser.add_argument(
        "--provider",
        default="fake",
        help="Provider to evaluate: ollama | openai | anthropic | fake",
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
        f"Roxa Eval Run — provider={payload['provider']} model={payload['model']} "
        f"(n={payload['n']})"
    )
    print("-" * 74)
    for row in payload["items"]:
        status_str = "VALID" if row["schema_valid"] else "FAIL "
        print(
            f"  {row['id']:<8}  {row['task']:<14}  schema={status_str}  "
            f"score={row['score']:.2f}  latency={row['latency_ms']}ms"
        )
    print("-" * 74)
    print(
        f"Schema Pass Rate: {payload['schema_pass_rate'] * 100:.1f}%  |  "
        f"Eval Score: {payload['eval_score'] * 100:.1f}%  |  "
        f"p95 Latency: {payload['p95_latency_ms']} ms  |  "
        f"Est. Cost/1k: ${payload['est_cost_per_1k_usd']:.4f}"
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
