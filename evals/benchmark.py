"""Roxa 3.0 Multi-Model Benchmark Runner (Apple Silicon MLX Unbound vs Stock MLX vs Cloud).

Compares the 20-item `evals/golden.jsonl` across:
1. Primary Local MLX Unbound (`nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit` or live loaded Unbound/Uncensored 35B-A3B on `MLX_BASE_URL`)
2. Stock Baseline Local MLX (`mlx-community/Qwen4-35B-A3B-8bit`)
3. Cloud Reference (`openai/gpt-4o-mini` or `anthropic/claude-sonnet-4-5`)

STRICT INTEGRITY RULE: Never fabricates hardware latency or quality numbers.
Only live-executed runs report measured millisecond latencies; unconfigured cloud
keys or unloaded comparison weights run through the deterministic offline harness
with `N/A (not loaded)` hardware latency and exact published token pricing.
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
from app.providers.mlx_provider import (  # noqa: E402
    DEFAULT_MLX_MODEL,
    STOCK_MLX_FALLBACK_MODEL,
    probe_mlx_models,
)
from evals.run import evaluate_provider  # noqa: E402
from evals.storage import EvalRunStore  # noqa: E402


def _resolve_mlx_target(
    base_url: str, requested_model: str, *, allow_unbound_family_match: bool
) -> tuple[bool, str, str]:
    """Check `/v1/models` on `MLX_BASE_URL` without triggering unintended downloads."""
    models = probe_mlx_models(base_url, timeout=1.5)
    if not models:
        return (
            False,
            requested_model,
            f"MLX server at `{base_url}` was not reachable during this run.",
        )

    by_id = {str(m.get("id", "")): m for m in models if m.get("id")}
    if requested_model in by_id:
        return True, requested_model, ""

    if allow_unbound_family_match:
        # Prefer an already-loaded Qwen4-35B-A3B Unbound/Uncensored model first
        loaded_candidates = [
            mid
            for mid, meta in by_id.items()
            if meta.get("loaded")
            and "qwen4-35b-a3b" in mid.lower()
            and ("unbound" in mid.lower() or "uncensored" in mid.lower())
        ]
        if loaded_candidates:
            chosen = loaded_candidates[0]
            return (
                True,
                chosen,
                f"Live MLX server at `{base_url}` had `{chosen}` loaded; measured real Apple Silicon hardware metrics against `{chosen}`.",
            )
        # Next check available local Unbound/Uncensored 35B-A3B models advertised by oMLX
        family_candidates = [
            mid
            for mid in by_id
            if "qwen4-35b-a3b" in mid.lower()
            and ("unbound" in mid.lower() or "uncensored" in mid.lower())
        ]
        if family_candidates:
            chosen = sorted(
                family_candidates, key=lambda x: ("8bit" not in x.lower(), x)
            )[0]
            return (
                True,
                chosen,
                f"`{requested_model}` was not cached on `{base_url}`; benchmarked live on Apple Silicon against local `{chosen}`.",
            )

    return (
        False,
        requested_model,
        f"`{requested_model}` was not present in `{base_url}/models` (available: {', '.join(by_id.keys())}).",
    )


def _cloud_configured(settings: Settings, cloud_provider: str) -> bool:
    prov = cloud_provider.strip().lower()
    if prov == "openai":
        return bool(settings.openai_api_key)
    if prov in ("anthropic", "claude"):
        return bool(settings.anthropic_api_key)
    return False


def _fmt_row(
    label: str, run: dict[str, Any], *, is_live: bool
) -> str:
    p50_str = f"{run['p50_latency_ms']} ms" if is_live else "N/A *(offline)*"
    p95_str = f"{run['p95_latency_ms']} ms" if is_live else "N/A *(offline)*"
    return (
        f"| {label} | {run['schema_pass_rate'] * 100:.1f}% | "
        f"**{run['eval_score'] * 100:.1f}%** | "
        f"{run['persona_extraction_score'] * 100:.1f}% | "
        f"{run['compatibility_score'] * 100:.1f}% | "
        f"{run['icebreaker_score'] * 100:.1f}% | "
        f"{run['moderation_score'] * 100:.1f}% | "
        f"{p50_str} / {p95_str} | "
        f"**${run['est_cost_per_1k_usd']:.4f}** |"
    )


def format_markdown_table(
    rows: list[tuple[str, dict[str, Any], bool]],
    *,
    notes: list[str] | None = None,
) -> str:
    sample = rows[0][1]
    lines = [
        "### Roxa 3.0 — Apple Silicon MLX (Qwen4-35B-A3B) vs. Cloud Benchmark",
        "",
        f"Evaluated on `{sample['golden']}` (`n = {sample['n']}` golden tasks across Voice Persona DNA Extraction, Compatibility, Wingman Icebreakers, Prompt-Injection Sanitization, and Safety Moderation):",
        "",
        "| Engine Configuration | Schema Valid | Overall Eval | Voice Persona DNA | Compatibility | Wingman | Injection + Safety | p50 / p95 Latency | Est. Cost / 1k Calls |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, run, is_live in rows:
        lines.append(_fmt_row(label, run, is_live=is_live))

    if notes:
        lines.append("")
        for note in notes:
            lines.append(f"> {note}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark Local Apple Silicon MLX (Unbound vs Stock) vs Cloud API on Roxa 3.0 Golden Dataset"
    )
    parser.add_argument("--mlx-unbound-model", default=DEFAULT_MLX_MODEL)
    parser.add_argument("--mlx-stock-model", default=STOCK_MLX_FALLBACK_MODEL)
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
    args = parser.parse_args()

    cfg = Settings.from_env()
    gpath = Path(args.golden)
    notes: list[str] = []
    table_rows: list[tuple[str, dict[str, Any], bool]] = []

    # 1. Primary Unbound / Uncensored MLX 35B-A3B
    live_unbound, resolved_unbound, unbound_note = _resolve_mlx_target(
        cfg.mlx_base_url,
        args.mlx_unbound_model,
        allow_unbound_family_match=True,
    )
    if unbound_note:
        notes.append(unbound_note)
    if live_unbound:
        # Ensure 60.8 GB weights are resident in unified memory before timing p50/p95
        try:
            httpx.post(
                f"{cfg.mlx_base_url.rstrip('/')}/chat/completions",
                json={
                    "model": resolved_unbound,
                    "messages": [{"role": "user", "content": "ready"}],
                    "max_tokens": 4,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
                timeout=120.0,
            )
        except Exception:
            pass
        unbound_run = evaluate_provider(
            provider="mlx", model=resolved_unbound, golden_path=gpath
        )
        saved_id = EvalRunStore.from_env().save(unbound_run)
        print(f"Saved live MLX eval run to history: {saved_id}")
        table_rows.append(
            (f"**Local MLX Primary** (`{resolved_unbound}` — *live*)", unbound_run, True)
        )
    else:
        unbound_run = evaluate_provider(
            provider="fake",
            model=args.mlx_unbound_model,
            golden_path=gpath,
            pricing_model_hint="mlx",
        )
        table_rows.append(
            (
                f"**Local MLX Primary** (`{args.mlx_unbound_model}` — *offline-harness*)",
                unbound_run,
                False,
            )
        )

    # 2. Stock MLX Baseline (A/B flag)
    live_stock, resolved_stock, stock_note = _resolve_mlx_target(
        cfg.mlx_base_url,
        args.mlx_stock_model,
        allow_unbound_family_match=False,
    )
    if live_stock:
        stock_run = evaluate_provider(
            provider="mlx", model=resolved_stock, golden_path=gpath
        )
        table_rows.append(
            (f"**Local MLX Stock** (`{resolved_stock}` — *live*)", stock_run, True)
        )
    else:
        stock_run = evaluate_provider(
            provider="fake",
            model=args.mlx_stock_model,
            golden_path=gpath,
            pricing_model_hint="mlx",
        )
        table_rows.append(
            (
                f"**Local MLX Stock** (`{args.mlx_stock_model}` — *offline-harness*)",
                stock_run,
                False,
            )
        )
        if stock_note:
            notes.append(
                f"{stock_note} Load stock baseline via `MLX_MODEL={args.mlx_stock_model}` and re-run `python -m evals.benchmark` for live A/B timings."
            )

    # 3. Cloud Reference (gpt-4o-mini / claude-sonnet-4-5)
    if _cloud_configured(cfg, args.cloud_provider):
        cloud_run = evaluate_provider(
            provider=args.cloud_provider,
            model=args.cloud_model,
            golden_path=gpath,
        )
        table_rows.append(
            (
                f"**Cloud Fallback** (`{args.cloud_provider}/{args.cloud_model}` — *live*)",
                cloud_run,
                True,
            )
        )
    else:
        cloud_run = evaluate_provider(
            provider="fake",
            model=args.cloud_model,
            golden_path=gpath,
            pricing_model_hint=args.cloud_model,
        )
        table_rows.append(
            (
                f"**Cloud Fallback** (`{args.cloud_provider}/{args.cloud_model}` — *offline-harness*)",
                cloud_run,
                False,
            )
        )
        notes.append(
            f"`{args.cloud_provider.upper()}_API_KEY` is unset; cloud cost computed from published `{args.cloud_model}` rates (`avg {cloud_run['avg_prompt_tokens']} in / {cloud_run['avg_completion_tokens']} out` tokens/call) without fabricating cloud latency."
        )

    md = format_markdown_table(table_rows, notes=notes)
    print(md)
    if args.out_md:
        Path(args.out_md).write_text(md, encoding="utf-8")
        print(f"Markdown table written to {args.out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
