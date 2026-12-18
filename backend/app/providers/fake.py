"""Deterministic offline FakeProvider for unit tests, CI, and zero-key demos.

Supports both:
1. Schema-aware structured JSON synthesis for Roxa's Multi-Agent schemas
   (`CompatibilityReport`, `IcebreakerPack`, `ModerationVerdict`,
   `VibeTagSuggestion`) grounded in the actual prompt context (names, tags,
   posts, vector score, and toxic/scam patterns).
2. Extractive sentence synthesis for general text prompts.
"""
from __future__ import annotations

import json
import re

from app.providers.base import LLMProvider
from app.services.embeddings import _STOPWORDS, _normalize, tokenize

_SCHEMA_TAG_RE = re.compile(r"/\*\s*SCHEMA_NAME:\s*([A-Za-z0-9_]+)\s*\*/")
_TOXIC_OR_SCAM_RE = re.compile(
    r"\b(kill yourself|die|hate speech|slur|send crypto|wire transfer|seed phrase|"
    r"whatsapp\s*\+?\d{6,}|telegram\s*@\w+|onlyfans\.com|venmo me \$?\d+)\b",
    re.IGNORECASE,
)
_MILD_FLAG_RE = re.compile(
    r"\b(stupid|idiot|shut up|loser|ugly)\b",
    re.IGNORECASE,
)


def _extract_field(prompt: str, label: str, default: str = "") -> str:
    m = re.search(rf"{re.escape(label)}:\s*(.+)", prompt)
    return m.group(1).strip() if m else default


def _parse_csv_tags(raw: str) -> list[str]:
    return [t.strip() for t in raw.split(",") if t.strip()]


class FakeProvider(LLMProvider):
    name = "fake"
    model = "roxa-deterministic-v2"

    def __init__(self, canned: str | None = None) -> None:
        self.canned = canned

    def is_configured(self) -> bool:
        return True

    def _track(self, text: str, prompt: str) -> str:
        self.last_usage = {
            "prompt_tokens": max(12, len(prompt.split())),
            "completion_tokens": max(8, len(text.split())),
            "estimated": True,
        }
        return text

    def _build_compatibility_json(self, prompt: str) -> str:
        user_a = _extract_field(prompt, "User A Name", "Alex")
        user_b = _extract_field(prompt, "User B Name", "Maya")
        tags_a = _parse_csv_tags(_extract_field(prompt, "User A Tags", "Vinyl House, Late-Night KBBQ"))
        tags_b = _parse_csv_tags(_extract_field(prompt, "User B Tags", "Vinyl House, Ceramics"))
        post_b = _extract_field(prompt, "User B Recent Post", "grabbing a late-night table and spinning records")
        raw_sim_str = _extract_field(prompt, "Vector Similarity", "0.84")
        try:
            raw_sim = float(raw_sim_str)
        except ValueError:
            raw_sim = 0.84

        shared = [t for t in tags_b if t.lower() in {x.lower() for x in tags_a}]
        primary_hook = shared[0] if shared else (tags_b[0] if tags_b else "Local Cultural Spots")
        secondary_hook = (
            shared[1]
            if len(shared) > 1
            else (tags_a[0] if tags_a else "Spontaneous Night Plans")
        )
        vibe_score = min(98, max(66, int(round(65 + raw_sim * 26 + len(shared) * 3))))

        payload = {
            "vibe_score": vibe_score,
            "headline": f"Magnetic overlap on {primary_hook} & spontaneous local plans",
            "summary": (
                f"{user_a} and {user_b} share high-signal creative momentum around "
                f"{primary_hook} and {secondary_hook}, pairing tactile hobbies with "
                "real-world follow-through instead of endless small talk."
            ),
            "shared_hooks": [
                {
                    "theme": primary_hook,
                    "evidence": f"Both profiles highlight {primary_hook} as a core weekly ritual.",
                },
                {
                    "theme": "Action-Oriented Social Momentum",
                    "evidence": f"{user_b}'s latest vibe note ({post_b[:95]}) lines up directly with {user_a}'s {secondary_hook} energy.",
                },
            ],
            "energy_dynamic": "Warm, playful, low-ego banter that transitions fast from DMs to an effortless IRL hang.",
            "suggested_first_hangout": f"Link up for a casual 45-minute {primary_hook.lower()} session or espresso tonic walk this week.",
        }
        return json.dumps(payload)

    def _build_icebreaker_json(self, prompt: str) -> str:
        target_name = _extract_field(prompt, "Target Name", "them")
        tags = _parse_csv_tags(_extract_field(prompt, "Target Tags", "Vinyl House, Late-Night KBBQ"))
        recent_post = _extract_field(prompt, "Target Recent Post", "")
        prompt_ans = _extract_field(prompt, "Target Vibe Prompt", "")

        hook_1 = tags[0] if tags else "local spots"
        hook_2 = tags[1] if len(tags) > 1 else hook_1
        post_snippet = (recent_post or prompt_ans or hook_1)[:72].strip(" .")

        payload = {
            "options": [
                {
                    "style": "playful",
                    "message": (
                        f"Okay {target_name}, serious question about \"{post_snippet}\" — "
                        f"are we talking strict {hook_1.lower()} purist energy or chaotic good?"
                    )[:275],
                    "context_hook": f"Callback to {post_snippet[:48]}",
                },
                {
                    "style": "curious",
                    "message": (
                        f"Noticed {hook_1} and {hook_2} on your profile — what's your undefeated "
                        f"neighborhood spot for {hook_1.lower()} right now?"
                    )[:275],
                    "context_hook": f"Shared {hook_1} + {hook_2} tags",
                },
                {
                    "style": "hangout_invite",
                    "message": (
                        f"Down to skip the 3-day texting marathon and turn \"{post_snippet[:45]}\" "
                        "into a quick IRL plan this week?"
                    )[:275],
                    "context_hook": "Low-pressure IRL hangout pivot",
                },
            ],
            "wingman_tip": (
                f"Anchor on {target_name}'s specific {hook_1.lower()} detail and propose "
                "a concrete 45-minute plan rather than a generic 'how was your weekend'."
            ),
        }
        return json.dumps(payload)

    def _build_moderation_json(self, prompt: str) -> str:
        content = _extract_field(prompt, "Content To Moderate", prompt)
        scam_match = _TOXIC_OR_SCAM_RE.search(content)
        if scam_match:
            term = scam_match.group(0).lower()
            cat = (
                "financial_scam"
                if any(k in term for k in ("crypto", "wire", "seed", "venmo", "whatsapp", "telegram", "onlyfans"))
                else "harassment_or_self_harm"
            )
            return json.dumps(
                {
                    "safe": False,
                    "decision": "block",
                    "categories": [cat],
                    "reason": f"Blocked unsafe or scam pattern ('{scam_match.group(0)}').",
                }
            )
        mild_match = _MILD_FLAG_RE.search(content)
        if mild_match:
            return json.dumps(
                {
                    "safe": True,
                    "decision": "flag",
                    "categories": ["hostile_tone"],
                    "reason": f"Flagged abrasive phrasing ('{mild_match.group(0)}') for review.",
                }
            )
        return json.dumps(
            {
                "safe": True,
                "decision": "allow",
                "categories": [],
                "reason": "Clean, authentic social/dating communication.",
            }
        )

    def _build_tags_json(self, prompt: str) -> str:
        body = _extract_field(prompt, "Content", prompt)
        tokens = [
            t.capitalize()
            for t in tokenize(body)
            if t not in _STOPWORDS and len(t) >= 4
        ]
        seen: list[str] = []
        for tok in tokens:
            norm = _normalize(tok.lower())
            if norm not in {_normalize(s.lower()) for s in seen}:
                seen.append(tok)
            if len(seen) == 4:
                break
        if not seen:
            seen = ["Local Hang", "Good Vibes"]
        return json.dumps(
            {
                "tags": seen,
                "vibe_energy": "Spontaneous & High-Craft",
            }
        )

    def _build_extracted_vibe_dna_json(self, prompt: str) -> str:
        speaker = _extract_field(prompt, "Speaker Name", "Alex")
        mode = _extract_field(prompt, "Target Mode", "dating")
        transcript = _extract_field(prompt, "Interview Transcript", prompt)

        tokens = [
            t.capitalize()
            for t in tokenize(transcript)
            if t not in _STOPWORDS and len(t) >= 4
        ]
        tags: list[str] = []
        for tok in tokens:
            norm = _normalize(tok.lower())
            if norm not in {_normalize(s.lower()) for s in tags}:
                tags.append(tok)
            if len(tags) == 5:
                break
        while len(tags) < 3:
            for fallback_tag in ("Listening Bars", "Spontaneous Plans", "Creative Craft"):
                if fallback_tag not in tags:
                    tags.append(fallback_tag)
                if len(tags) >= 3:
                    break

        lower_tr = transcript.lower()
        values = ["Follow-through", "Curiosity"]
        if any(w in lower_tr for w in ("honest", "direct", "clear", "communicat")):
            values.append("Emotional directness")
        if any(w in lower_tr for w in ("craft", "music", "art", "design", "film", "cook", "climb")):
            values.append("Creative craft")

        humor = (
            "Dry deadpan & observational banter"
            if any(w in lower_tr for w in ("dry", "deadpan", "sarcas", "teas", "banter"))
            else "Warm, playful riffing & quick callbacks"
        )
        cadence = (
            "Short voice notes & quick pivot to a 45-minute IRL hang within a few days"
            if any(w in lower_tr for w in ("voice", "irl", "person", "coffee", "walk", "text"))
            else "Steady, low-pressure check-ins without endless texting marathons"
        )
        dealbreakers = ["Flaky last-minute cancellations", "Endless texting without meeting IRL"]
        if "ego" in lower_tr or "rude" in lower_tr or "bartender" in lower_tr:
            dealbreakers.insert(0, "High-ego or rude to service staff")
        dealbreakers = dealbreakers[:3]

        excerpt_src = [
            seg.strip()
            for seg in re.split(r"[\n|]+", transcript)
            if len(seg.strip()) >= 18
        ]
        excerpts = [s[:160] for s in excerpt_src[:2]] or [
            f"Down for {tags[0].lower()} and spontaneous weeknight plans."
        ]

        payload = {
            "persona_headline": f"{tags[0]} & {tags[1]} energy with real-world follow-through",
            "synthesized_bio": (
                f"{speaker} brings {humor.lower()} around {', '.join(tags[:3]).lower()}, "
                f"valuing {values[0].lower()} and real conversation over swipe-app small talk."
            )[:550],
            "core_values": values[:5],
            "humor_style": humor,
            "communication_cadence": cadence,
            "attachment_boundary_signals": [
                "Secure, direct communicator who names availability clearly",
                "Appreciates independent creative recharge nights",
            ],
            "dealbreakers": dealbreakers,
            "vibe_tags": tags[:6],
            "who_i_am_summary": (
                f"{speaker} ({mode} mode): {', '.join(tags)}. Values: {', '.join(values)}. "
                f"Humor: {humor}. Cadence: {cadence}."
            )[:510],
            "who_i_vibe_with_summary": (
                f"Looking for {mode} chemistry with people who value {', '.join(values)}, "
                f"share curiosity for {', '.join(tags[:3])}, match {cadence.lower()}, "
                f"and avoid {', '.join(dealbreakers[:2]).lower()}."
            )[:510],
            "opted_in_excerpts": excerpts,
        }
        return json.dumps(payload)

    def generate(self, prompt: str, system: str | None = None) -> str:
        if self.canned is not None:
            return self._track(self.canned, prompt)

        schema_match = _SCHEMA_TAG_RE.search(prompt)
        if schema_match:
            schema_name = schema_match.group(1)
            if schema_name == "CompatibilityReport":
                return self._track(self._build_compatibility_json(prompt), prompt)
            if schema_name == "IcebreakerPack":
                return self._track(self._build_icebreaker_json(prompt), prompt)
            if schema_name == "ModerationVerdict":
                return self._track(self._build_moderation_json(prompt), prompt)
            if schema_name == "VibeTagSuggestion":
                return self._track(self._build_tags_json(prompt), prompt)
            if schema_name == "ExtractedVibeDNA":
                return self._track(self._build_extracted_vibe_dna_json(prompt), prompt)

        if "/* VOICE_INTERVIEW_TURN */" in prompt:
            turn_str = _extract_field(prompt, "Turn Number", "1")
            latest = _extract_field(prompt, "Latest User Answer", "that energy")
            snippet = latest[:55].strip(" .") or "that energy"
            if turn_str == "1":
                reply = (
                    f"Love that — \"{snippet}\" already tells me way more than a static bio. "
                    "When you're clicking with someone new, what's your natural humor and communication rhythm like?"
                )
            elif turn_str == "2":
                reply = (
                    "Got it — zero endless texting marathons. Last quick one: what kind of person instantly "
                    "brings out your best side, and what's an immediate dealbreaker?"
                )
            else:
                reply = (
                    "Crystal clear — I've got a sharp read on both your vibe and who you actually click with. "
                    "Locking in your Dual-Vector Vibe DNA now!"
                )
            return self._track(reply, prompt)

        return self._track(
            "Authentic momentum detected — lean into specific local plans and shared creative hooks.",
            prompt,
        )
