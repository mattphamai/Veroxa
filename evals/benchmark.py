"""Local-vs-Cloud Multi-Agent Benchmark Runner (README Markdown Table Generator).

Evaluates the exact same `evals/golden.jsonl` across BOTH:
1. Local Ollama model (e.g., `llama3.1:8b` or `qwen2.5:14b`)
2. Cloud API model (e.g., OpenAI `gpt-4o-mini` or Anthropic `claude-sonnet-4-5`)

Also evaluates the **Hybrid Task-Routed** configuration (Local Ollama for lightweight
Safety/Moderation + Cloud API for creative Compatibility & Wingman agents) and prints
a paste-ready Markdown table with:
- Schema Pass Rate
- Eval Score (Overall + per-agent breakdown)
- p50 / p95 Latency
- Estimated Cost per 1,000 Calls ($)

Usage:
    # Live Local Ollama vs Live OpenAI (when Ollama is running & OPENAI_API_KEY is set):
    python -m evals.benchmark --local-model llama3.1:8b --cloud-provider openai --cloud-model gpt-4o-mini

    # Auto-detect live availability (falls back cleanly to deterministic CI dry-run if offline):
    python -m evals.benchmark
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
for p in (str(PROJECT_ROOT), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core.config import Settings  # noqa: E402
from evals.run import evaluate_provider  # noqa: E402


def _resolve_ollama_model(host: str, requested_model: str) -> tuple[bool, str, str]:
    """Return (available, resolved_model, status_note) by checking `/api/tags`."""
    try:
        resp = httpx.get(f"{host.rstrip('/')}/api/tags", timeout=1.5)
        if resp.status_code != 200:
            return False, requested_model, f"Ollama at `{host}` returned HTTP {resp.status_code}"
        pulled = [str(m.get("name", "")) for m in (resp.json().get("models") or []) if m.get("name")]
        if not pulled:
            return (
                False,
                requested_model,
                f"Ollama daemon is running at `{host}`, but no models are pulled yet (`ollama pull {requested_model}`).",
            )
        if requested_model in pulled:
            return True, requested_model, ""
        # Check prefix match (e.g. llama3.1:8b vs llama3.1:latest)
        base = requested_model.split(":")[0]
        for candidate in pulled:
            if candidate.startswith(base):
                return True, candidate, f"Used locally pulled `{candidate}` matching `{requested_model}`."
        return (
            True,
            pulled[0],
            f"`{requested_model}` not pulled locally; benchmarked live against pulled Ollama model `{pulled[0]}`.",
        )
    except Exception:
        return False, requested_model, f"Local Ollama (`{host}`) was offline during this run."


def _cloud_configured(settings: Settings, cloud_provider: str) -> bool:
    prov = cloud_provider.strip().lower()
    if prov == "openai":
        return bool(settings.openai_api_key)
    if prov in ("anthropic", "claude"):
        return bool(settings.anthropic_api_key)
    return False


def format_markdown_table(
    local_run: dict[str, Any],
    cloud_run: dict[str, Any],
    *,
    local_label: str,
    cloud_label: str,
    notes: list[str] | None = None,
) -> str:
    """Render a clean, README-pasteable Markdown comparison table."""
    # Compute Hybrid Task-Routed composite (4/12 Moderation calls on $0 local,
    # 8/12 Creative Compatibility+Wingman calls on cloud)
    hybrid_cost = round(cloud_run["est_cost_per_1k_usd"] * (8.0 / 12.0), 4)
    hybrid_score = round(
        (
            cloud_run["compatibility_score"]
            + cloud_run["icebreaker_score"]
            + local_run["moderation_score"]
        )
        / 3.0,
        4,
    )
    hybrid_schema = round(
        (cloud_run["schema_pass_rate"] * 8 + local_run["schema_pass_rate"] * 4)
        / 12.0,
        4,
    )
    hybrid_p95 = max(local_run["p95_latency_ms"], cloud_run["p95_latency_ms"])

    lines = [
        "### Roxa Multi-Agent Vibe Engine — Local vs. Cloud Benchmark",
        "",
        f"Evaluated on `{local_run['golden']}` (`n = {local_run['n']}` golden tasks across Compatibility, Wingman Icebreaker, and Safety Moderation):",
        "",
        "| Engine Configuration | Schema Pass Rate | Eval Score | Compatibility | Wingman Quality | Safety Accuracy | p95 Latency | Est. Cost / 1k Calls |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        (
            f"| **Local** (`{local_label}`) | {local_run['schema_pass_rate'] * 100:.1f}% | "
            f"**{local_run['eval_score'] * 100:.1f}%** | {local_run['compatibility_score'] * 100:.1f}% | "
            f"{local_run['icebreaker_score'] * 100:.1f}% | {local_run['moderation_score'] * 100:.1f}% | "
            f"{local_run['p95_latency_ms']} ms | **${local_run['est_cost_per_1k_usd']:.4f}** |"
        ),
        (
            f"| **Cloud** (`{cloud_label}`) | {cloud_run['schema_pass_rate'] * 100:.1f}% | "
            f"**{cloud_run['eval_score'] * 100:.1f}%** | {cloud_run['compatibility_score'] * 100:.1f}% | "
            f"{cloud_run['icebreaker_score'] * 100:.1f}% | {cloud_run['moderation_score'] * 100:.1f}% | "
            f"{cloud_run['p95_latency_ms']} ms | **${cloud_run['est_cost_per_1k_usd']:.4f}** |"
        ),
        (
            f"| **Hybrid Routed** *(Local Safety + Cloud Creative)* | {hybrid_schema * 100:.1f}% | "
            f"**{hybrid_score * 100:.1f}%** | {cloud_run['compatibility_score'] * 100:.1f}% | "
            f"{cloud_run['icebreaker_score'] * 100:.1f}% | {local_run['moderation_score'] * 100:.1f}% | "
            f"{hybrid_p95} ms | **${hybrid_cost:.4f}** *(-33% cost)* |"
        ),
    ]
    if notes:
        lines.append("")
        for note in notes:
            lines.append(f"> {note}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark Local Ollama vs Cloud API on Roxa's Golden Dataset"
    )
    parser.add_argument("--local-model", default="llama3.1:8b")
    parser.add_argument(
        "--cloud-provider",
        default="openai",
        choices=["openai", "anthropic"],
    )
    parser.add_argument("--cloud-model", default="gpt-4o-mini")
    parser.add_argument(
        "--golden",
        default=str(Path(__file__).resolve().parent / "golden.jsonl"),
    )
    parser.add_argument(
        "--out-md",
        default=str(Path(__file__).resolve().parent / "latest_benchmark.md"),
    )
    parser.add_argument(
        "--strict-live",
        action="store_true",
        help="Fail instead of using deterministic CI harness if Ollama or Cloud API key is absent",
    )
    args = parser.parse_args()

    cfg = Settings.from_env()
    gpath = Path(args.golden)
    notes: list[str] = []

    live_ollama, resolved_local_model, ollama_note = _resolve_ollama_model(
        cfg.ollama_host, args.local_model
    )
    live_cloud = _cloud_configured(cfg, args.cloud_provider)

    if args.strict_live and not (live_ollama and live_cloud):
        missing = []
        if not live_ollama:
            missing.append(ollama_note or f"Ollama ({args.local_model})")
        if not live_cloud:
            missing.append(f"{args.cloud_provider.upper()}_API_KEY")
        print(
            f"ERROR (--strict-live): Missing live endpoints: {'; '.join(missing)}",
            file=sys.stderr,
        )
        return 1

    if live_ollama:
        local_run = evaluate_provider(
            provider="ollama", model=resolved_local_model, golden_path=gpath
        )
        local_label = f"ollama/{resolved_local_model}"
        if ollama_note:
            notes.append(ollama_note)
    else:
        local_run = evaluate_provider(
            provider="fake",
            model=args.local_model,
            golden_path=gpath,
            pricing_model_hint="ollama",
        )
        local_label = f"ollama/{args.local_model} [offline-sim]"
        notes.append(
            f"{ollama_note} Schema & $0 local cost pipeline verified via deterministic harness; run `ollama pull {args.local_model}` for live hardware latency."
        )

    if live_cloud:
        cloud_run = evaluate_provider(
            provider=args.cloud_provider,
            model=args.cloud_model,
            golden_path=gpath,
        )
        cloud_label = f"{args.cloud_provider}/{args.cloud_model}"
    else:
        cloud_run = evaluate_provider(
            provider="fake",
            model=args.cloud_model,
            golden_path=gpath,
            pricing_model_hint=args.cloud_model,
        )
        cloud_label = f"{args.cloud_provider}/{args.cloud_model} [offline-sim]"
        notes.append(
            f"`{args.cloud_provider.upper()}_API_KEY` was not set in `.env`; token pricing computed at published `{args.cloud_model}` rates (`avg {cloud_run['avg_prompt_tokens']} in / {cloud_run['avg_completion_tokens']} out` tokens/call). Set key and re-run `python -m evals.benchmark` for live cloud timings."
        )

    md = format_markdown_table(
        local_run,
        cloud_run,
        local_label=local_label,
        cloud_label=cloud_label,
        notes=notes,
    )
    print(md)
    if args.out_md:
        Path(args.out_md).write_text(md, encoding="utf-8")
        print(f"Markdown table written to {args.out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
