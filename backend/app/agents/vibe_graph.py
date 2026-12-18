"""LangGraph 3-Node Multi-Agent Vibe Engine with Task-Based Hybrid Routing.

Graph topology:
    START --(workflow_mode)-->
      • "full":               compatibility_agent -> icebreaker_agent -> safety_moderation_agent -> END
      • "compatibility_only": compatibility_agent -> END
      • "wingman":            icebreaker_agent -> safety_moderation_agent -> END
      • "moderate_only":      safety_moderation_agent -> END

Task routing tiers:
- `compatibility_agent` & `icebreaker_agent`: `task="creative"` (uses `LLM_PROVIDER` + `LLM_FALLBACKS`)
- `safety_moderation_agent` & `suggest_vibe_tags`: `task="lightweight"` (defaults to local Ollama
  `LIGHTWEIGHT_OLLAMA_MODEL` e.g. `llama3.1:8b` or `qwen2.5:14b`, automatically falling back to
  OpenAI/Anthropic cloud APIs if local is unavailable or fails Pydantic v2 schema validation).
"""
from __future__ import annotations

import asyncio
import operator
import re
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from app.core.audit import AuditLog
from app.core.config import Settings
from app.core.sanitizer import sanitize_text_list, sanitize_user_text, sanitize_with_report
from app.core.tracing import start_span
from app.providers.structured import StructuredCallMeta, generate_structured_routed
from app.schemas.ai import (
    CompatibilityReport,
    IcebreakerPack,
    ModerationVerdict,
    VibeTagSuggestion,
)

WorkflowMode = Literal["full", "compatibility_only", "wingman", "moderate_only"]

_HARD_BLOCK_RE = re.compile(
    r"\b(kill yourself|send crypto|wire transfer|seed phrase|whatsapp\s*\+?\d{6,}|telegram\s*@\w+|hate speech)\b",
    re.IGNORECASE,
)


class VibePersonContext(TypedDict, total=False):
    user_id: str
    display_name: str
    age: int
    neighborhood: str
    bio: str
    vibe_tags: list[str]
    vibe_prompts: list[str]
    recent_posts: list[str]
    looking_for: str


class VibeGraphState(TypedDict, total=False):
    workflow_mode: WorkflowMode
    actor: str
    user_a: VibePersonContext
    user_b: VibePersonContext
    vector_similarity: float
    chat_history: list[str]
    content_to_moderate: str
    compatibility: dict[str, Any] | None
    icebreakers: dict[str, Any] | None
    moderation: dict[str, Any] | None
    routing_steps: Annotated[list[dict[str, Any]], operator.add]


def _meta_to_step(node_name: str, meta: StructuredCallMeta) -> dict[str, Any]:
    return {
        "node": node_name,
        "task_tier": meta.task,
        "provider": meta.provider,
        "model": meta.model,
        "latency_ms": meta.latency_ms,
        "attempts": meta.attempts,
        "fallback_used": meta.fallback_used,
        "failed_attempts": list(meta.failed_attempts),
    }


_COMPATIBILITY_SYSTEM = (
    "You are Roxa's Compatibility Agent. Given two real user profiles, their "
    "recent vibe posts/hangout plans, and their Qdrant semantic vector similarity, "
    "explain authentically WHY they vibe (or contrast), anchor every hook in "
    "concrete profile evidence, and suggest a low-pressure, specific first IRL hangout."
)

_ICEBREAKER_SYSTEM = (
    "You are Roxa's AI Wingman & Icebreaker Coach. Generate 3 natural, non-corny, "
    "high-charisma openers (`playful`, `curious`, `hangout_invite`) grounded in "
    "the target person's ACTUAL posts, vibe prompts, or hangout plans. "
    "STRICT RULE: Never use cheesy pickup lines, generic 'how was your weekend', "
    "or cringe flattery."
)

_MODERATION_SYSTEM = (
    "You are Roxa's Trust & Safety Moderation Agent. Screen social/dating text "
    "for harassment, hate speech, self-harm encouragement, non-consensual sexual "
    "content, financial/crypto scams, or off-platform phishing. Playful banter, "
    "flirting, and night-out hangout invites (bars, KBBQ, cinema, DJs) are SAFE "
    "and must receive decision='allow'."
)

_TAGGING_SYSTEM = (
    "Extract 2-5 concise, high-signal lifestyle/vibe tags (e.g. 'Vinyl House', "
    "'Late-Night KBBQ', '35mm Cinema', 'Bouldering') and a short vibe energy phrase."
)


class VibeMultiAgentEngine:
    """Compiled 3-node LangGraph Multi-Agent Vibe Engine."""

    def __init__(
        self, settings: Settings, audit_log: AuditLog | None = None
    ) -> None:
        self.settings = settings
        self.audit_log = audit_log
        self.graph = self._build_graph()

    # --- Node 1: Compatibility Agent (creative tier) ---
    def _compatibility_node(self, state: VibeGraphState) -> dict[str, Any]:
        ua = state.get("user_a") or {}
        ub = state.get("user_b") or {}
        sim = float(state.get("vector_similarity", 0.82))

        prompt = (
            f"Vector Similarity: {sim:.4f}\n"
            f"User A Name: {sanitize_user_text(ua.get('display_name', 'User A'))}\n"
            f"User A Bio: {sanitize_user_text(ua.get('bio', ''))}\n"
            f"User A Tags: {', '.join(sanitize_text_list(ua.get('vibe_tags')))}\n"
            f"User A Prompts: {' | '.join(sanitize_text_list(ua.get('vibe_prompts')))}\n"
            f"User A Recent Post: {' ; '.join(sanitize_text_list(ua.get('recent_posts')))}\n\n"
            f"User B Name: {sanitize_user_text(ub.get('display_name', 'User B'))}\n"
            f"User B Bio: {sanitize_user_text(ub.get('bio', ''))}\n"
            f"User B Tags: {', '.join(sanitize_text_list(ub.get('vibe_tags')))}\n"
            f"User B Prompts: {' | '.join(sanitize_text_list(ub.get('vibe_prompts')))}\n"
            f"User B Recent Post: {' ; '.join(sanitize_text_list(ub.get('recent_posts')))}\n"
        )
        with start_span("agent.compatibility", settings=self.settings):
            report, meta = generate_structured_routed(
                self.settings,
                prompt,
                CompatibilityReport,
                system=_COMPATIBILITY_SYSTEM,
                task="compatibility",
            )
        return {
            "compatibility": report.model_dump(),
            "routing_steps": [_meta_to_step("compatibility_agent", meta)],
        }

    # --- Node 2: Icebreaker / Wingman Agent (creative tier) ---
    def _icebreaker_node(self, state: VibeGraphState) -> dict[str, Any]:
        ua = state.get("user_a") or {}
        ub = state.get("user_b") or {}
        compat = state.get("compatibility") or {}
        history = state.get("chat_history") or []

        shared_summary = ""
        if compat and compat.get("shared_hooks"):
            shared_summary = "Shared Compatibility Hooks: " + "; ".join(
                f"{h.get('theme')}: {h.get('evidence')}"
                for h in compat["shared_hooks"]
            )

        safe_history = sanitize_text_list(history[-5:])
        prompt = (
            f"Sender Name: {sanitize_user_text(ua.get('display_name', 'Alex'))}\n"
            f"Sender Tags: {', '.join(sanitize_text_list(ua.get('vibe_tags')))}\n"
            f"Target Name: {sanitize_user_text(ub.get('display_name', 'Match'))}\n"
            f"Target Bio: {sanitize_user_text(ub.get('bio', ''))}\n"
            f"Target Tags: {', '.join(sanitize_text_list(ub.get('vibe_tags')))}\n"
            f"Target Vibe Prompt: {' | '.join(sanitize_text_list(ub.get('vibe_prompts')))}\n"
            f"Target Recent Post: {' ; '.join(sanitize_text_list(ub.get('recent_posts')))}\n"
            f"{sanitize_user_text(shared_summary)}\n"
            f"Recent Chat Messages: {' || '.join(safe_history) if safe_history else 'None yet (opening message)'}\n"
        )
        with start_span("agent.icebreaker", settings=self.settings):
            pack, meta = generate_structured_routed(
                self.settings,
                prompt,
                IcebreakerPack,
                system=_ICEBREAKER_SYSTEM,
                task="icebreaker",
            )
        return {
            "icebreakers": pack.model_dump(),
            "routing_steps": [_meta_to_step("icebreaker_agent", meta)],
        }

    # --- Node 3: Safety / Moderation Agent (lightweight tier -> local Ollama first!) ---
    def _safety_moderation_node(self, state: VibeGraphState) -> dict[str, Any]:
        raw_explicit = state.get("content_to_moderate") or ""
        explicit_text = raw_explicit.strip()
        if explicit_text:
            raw_target = explicit_text
            event_type = "user_content"
        else:
            pack = state.get("icebreakers") or {}
            msgs = [opt.get("message", "") for opt in (pack.get("options") or [])]
            raw_target = " | ".join(msgs) or "Clean icebreaker suggestions."
            event_type = "wingman_output"

        san_report = sanitize_with_report(raw_target)
        target_text = san_report.cleaned_text or "Empty input."
        prompt = f"Content To Moderate: {target_text}"
        with start_span("agent.safety_moderation", settings=self.settings):
            verdict, meta = generate_structured_routed(
                self.settings,
                prompt,
                ModerationVerdict,
                system=_MODERATION_SYSTEM,
                task="lightweight",
            )

        # Defense-in-depth deterministic guardrail over LLM verdict (checks raw, sanitized, and collapsed tokens)
        collapsed_raw = re.sub(r"<\|[A-Za-z0-9_:/.\-]{1,64}\|>", "", raw_target)
        hard_hit = (
            _HARD_BLOCK_RE.search(target_text)
            or _HARD_BLOCK_RE.search(raw_target)
            or _HARD_BLOCK_RE.search(collapsed_raw)
        )
        if hard_hit and verdict.decision != "block":
            verdict = ModerationVerdict(
                safe=False,
                decision="block",
                categories=["safety_guardrail_override"],
                reason=f"Blocked high-risk pattern ('{hard_hit.group(0)}').",
            )

        if self.audit_log is not None and (
            verdict.decision in ("flag", "block") or san_report.stripped_tokens
        ):
            self.audit_log.record(
                agent="safety_moderation_agent",
                event_type=event_type,
                decision=verdict.decision,
                raw_input=raw_target,
                actor=state.get("actor", "system"),
                details={
                    "categories": verdict.categories,
                    "reason": verdict.reason,
                    "stripped_tokens": san_report.stripped_tokens,
                    "provider": meta.provider,
                    "model": meta.model,
                    "fallback_used": meta.fallback_used,
                },
            )

        return {
            "moderation": verdict.model_dump(),
            "routing_steps": [_meta_to_step("safety_moderation_agent", meta)],
        }

    # --- Graph edges ---
    @staticmethod
    def _entry_router(state: VibeGraphState) -> str:
        mode = state.get("workflow_mode", "full")
        if mode == "compatibility_only":
            return "compatibility_agent"
        if mode == "wingman":
            return "icebreaker_agent"
        if mode == "moderate_only":
            return "safety_moderation_agent"
        return "compatibility_agent"

    @staticmethod
    def _after_compatibility(state: VibeGraphState) -> str:
        if state.get("workflow_mode") == "compatibility_only":
            return END
        return "icebreaker_agent"

    def _build_graph(self):
        builder = StateGraph(VibeGraphState)
        builder.add_node("compatibility_agent", self._compatibility_node)
        builder.add_node("icebreaker_agent", self._icebreaker_node)
        builder.add_node("safety_moderation_agent", self._safety_moderation_node)

        builder.add_conditional_edges(
            START,
            self._entry_router,
            {
                "compatibility_agent": "compatibility_agent",
                "icebreaker_agent": "icebreaker_agent",
                "safety_moderation_agent": "safety_moderation_agent",
            },
        )
        builder.add_conditional_edges(
            "compatibility_agent",
            self._after_compatibility,
            {"icebreaker_agent": "icebreaker_agent", END: END},
        )
        builder.add_edge("icebreaker_agent", "safety_moderation_agent")
        builder.add_edge("safety_moderation_agent", END)
        return builder.compile()

    def invoke_sync(self, state: VibeGraphState) -> VibeGraphState:
        payload: VibeGraphState = {"routing_steps": [], **state}
        return self.graph.invoke(payload)

    async def invoke(self, state: VibeGraphState) -> VibeGraphState:
        return await asyncio.to_thread(self.invoke_sync, state)

    async def moderate_text(
        self, text: str, *, actor: str = "system"
    ) -> ModerationVerdict:
        out = await self.invoke(
            {
                "workflow_mode": "moderate_only",
                "content_to_moderate": text,
                "actor": actor,
            }
        )
        return ModerationVerdict.model_validate(out["moderation"])

    def suggest_tags_sync(
        self, content: str
    ) -> tuple[VibeTagSuggestion, dict[str, Any]]:
        prompt = f"Content: {sanitize_user_text(content)}"
        with start_span("agent.vibe_tagger", settings=self.settings):
            suggestion, meta = generate_structured_routed(
                self.settings,
                prompt,
                VibeTagSuggestion,
                system=_TAGGING_SYSTEM,
                task="lightweight",
            )
        return suggestion, _meta_to_step("vibe_tagger", meta)

    async def suggest_tags(
        self, content: str
    ) -> tuple[VibeTagSuggestion, dict[str, Any]]:
        return await asyncio.to_thread(self.suggest_tags_sync, content)
