"""Voice-First Onboarding ('Zero Typing' Spoken Vibe Interview) service.

Pipeline:
    16 kHz WAV Clip -> Local STT & Prompt Sanitizer -> Mandatory Safety Moderation
    -> Qwen4 Unbound (`enable_thinking=False`, streaming SSE tokens) -> 16 kHz WAV TTS
    -> Post-call `ExtractedVibeDNA` (`reasoning_effort="medium"` via `structured.py`)
    -> Dual-Vector Qdrant embedding (`Who I Am` + `Who I Vibe With`).

Privacy defaults:
- Local-first processing (`VOICE_LOCAL_ONLY=true`).
- Raw audio bytes are validated in-memory (`inspect_wav`) and discarded immediately
  unless explicit `store_audio_consent=True` is provided.
- Verbatim quotable excerpts are stored ONLY when `store_excerpts_consent=True`.
"""
from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Iterator
from typing import Any

from app.agents.vibe_graph import VibeMultiAgentEngine
from app.core.config import Settings
from app.core.redis_service import RedisService
from app.core.sanitizer import sanitize_text_list, sanitize_user_text, sanitize_with_report
from app.core.tracing import start_span
from app.providers.factory import stream_with_fallback
from app.providers.structured import StructuredCallMeta, generate_structured_routed
from app.schemas.ai import ExtractedVibeDNA, ModerationVerdict
from app.services.voice_vibe import (
    VoiceInputError,
    synthesize_spoken_reply,
    transcribe_wav_local,
)

VOICE_HOST_SYSTEM = (
    "You are Roxa's Voice Vibe Host — a sharp, warm, charismatic friend running a "
    "3-turn spoken vibe interview (zero forms, zero stiff dating-app bio prompts). "
    "React naturally to one concrete detail the speaker just shared in 1 short sentence, "
    "then ask ONE engaging spoken follow-up question. Keep your entire reply under "
    "45 words so it sounds natural out loud. Never be corny or robotic."
)

VIBE_DNA_SYSTEM = (
    "You are Roxa's Persona & Dual-Vector Vibe Profiling Engine. Given a speaker's "
    "onboarding interview transcript, extract a grounded ExtractedVibeDNA JSON object "
    "capturing their core values, humor style, communication cadence, healthy "
    "attachment/boundary signals, dealbreakers, 'who_i_am_summary' (their actual "
    "social/dating energy), and 'who_i_vibe_with_summary' (the specific energy, "
    "values, and rhythm they click with most). Ground every field in the transcript."
)

OPENING_QUESTIONS: dict[str, str] = {
    "dating": (
        "Hey! Skip the stiff bio forms — talk to me like a friend. What does an "
        "ideal spontaneous Tuesday night or Sunday afternoon look like when you're "
        "in your element?"
    ),
    "social": (
        "Hey! Zero forms here — just talk naturally. What's your favorite kind of "
        "spontaneous local hang or hobby ritual to pull friends into right now?"
    ),
}

_TURN_GOALS: dict[int, str] = {
    1: "Ask about their natural humor style, communication rhythm (voice notes vs texting vs quick IRL plans), and healthy space/boundaries.",
    2: "Ask what kind of person or energy immediately brings out their best side, plus one instant dealbreaker that makes them bounce.",
    3: "Wrap up warmly in 1-2 short sentences letting them know their Dual-Vector Vibe DNA is ready (do not ask another question).",
}


def build_opening_greeting(display_name: str, mode: str, settings: Settings) -> dict[str, Any]:
    first_name = (sanitize_user_text(display_name) or "friend").split(" ")[0]
    base_q = OPENING_QUESTIONS.get(mode, OPENING_QUESTIONS["dating"])
    spoken = f"Hey {first_name}! {base_q[5:]}"
    tts = synthesize_spoken_reply(spoken, tts_local_url=settings.tts_local_url)
    return {
        "turn_index": 0,
        "target_turns": 3,
        "interviewer_text": spoken,
        **tts,
    }


def decode_and_transcribe_turn(
    *,
    audio_wav_base64: str | None,
    transcript_hint: str | None,
    settings: Settings,
    store_audio_consent: bool = False,
) -> dict[str, Any]:
    """Decode optional 16 kHz WAV clip, run local STT/sanitization, and enforce raw-audio drop."""
    wav_bytes: bytes | None = None
    if audio_wav_base64:
        try:
            wav_bytes = base64.b64decode(audio_wav_base64, validate=True)
        except Exception as exc:
            raise VoiceInputError(f"Invalid base64 audio payload: {exc}") from exc

    raw_report = sanitize_with_report(transcript_hint)
    stt_res = transcribe_wav_local(
        wav_bytes,
        fallback_transcript=raw_report.cleaned_text,
        stt_local_url=settings.stt_local_url,
    )
    # Drop raw audio reference immediately when consent is False (default)
    raw_audio_retained = bool(wav_bytes is not None and store_audio_consent and not settings.voice_local_only)
    wav_bytes = None

    final_transcript = stt_res["transcript"]
    if not final_transcript:
        raise VoiceInputError(
            "Empty voice turn: provide either a spoken transcript or local STT audio."
        )

    return {
        "transcript": final_transcript,
        "stripped_tokens": raw_report.stripped_tokens,
        "stt_source": stt_res["stt_source"],
        "audio_meta": stt_res["audio_meta"],
        "raw_audio_retained": raw_audio_retained,
    }


def stream_interviewer_reply(
    settings: Settings,
    *,
    speaker_name: str,
    mode: str,
    turns: list[dict[str, str]],
) -> tuple[Iterator[str], str, float]:
    """Stream next adaptive interviewer response (`task='voice_fast'`, `enable_thinking=False`)."""
    user_turn_count = sum(1 for t in turns if t.get("role") == "user")
    goal = _TURN_GOALS.get(user_turn_count, _TURN_GOALS[3])
    latest_user = next(
        (t["text"] for t in reversed(turns) if t.get("role") == "user"), ""
    )
    formatted_history = "\n".join(
        f"{t['role'].upper()}: {sanitize_user_text(t['text'])}" for t in turns[-6:]
    )
    prompt = (
        f"/* VOICE_INTERVIEW_TURN */\n"
        f"Speaker Name: {sanitize_user_text(speaker_name)}\n"
        f"Mode: {mode}\n"
        f"Turn Number: {user_turn_count}\n"
        f"Latest User Answer: {sanitize_user_text(latest_user)}\n"
        f"Conversation So Far:\n{formatted_history}\n\n"
        f"Next Turn Goal: {goal}"
    )
    t0 = time.perf_counter()
    token_iter, provider_name = stream_with_fallback(
        settings, prompt, system=VOICE_HOST_SYSTEM, task="voice_fast"
    )
    return token_iter, provider_name, t0


def extract_vibe_dna_sync(
    settings: Settings,
    *,
    speaker_name: str,
    mode: str,
    user_answers: list[str],
    store_excerpts_consent: bool = True,
) -> tuple[ExtractedVibeDNA, StructuredCallMeta]:
    """Extract structured Dual-Vector Vibe DNA (`task='deep_profile'`, `reasoning_effort='medium'`)."""
    cleaned_answers = sanitize_text_list(user_answers)
    joined_transcript = " | ".join(cleaned_answers)
    prompt = (
        f"Speaker Name: {sanitize_user_text(speaker_name)}\n"
        f"Target Mode: {mode}\n"
        f"Interview Transcript: {joined_transcript}\n"
    )
    with start_span("onboarding.extract_vibe_dna", {"mode": mode}, settings=settings):
        dna, meta = generate_structured_routed(
            settings,
            prompt,
            ExtractedVibeDNA,
            system=VIBE_DNA_SYSTEM,
            task="deep_profile",
        )
    if not store_excerpts_consent:
        dna = dna.model_copy(update={"opted_in_excerpts": []})
    return dna, meta


async def save_onboarding_session(
    redis: RedisService, session_id: str, payload: dict[str, Any]
) -> None:
    await redis.set_json(f"onboard:{session_id}", payload, ttl_seconds=1800)


async def load_onboarding_session(
    redis: RedisService, session_id: str
) -> dict[str, Any] | None:
    return await redis.get_json(f"onboard:{session_id}")


async def clear_onboarding_session(redis: RedisService, session_id: str) -> None:
    await redis.invalidate_prefix(f"onboard:{session_id}")


def new_onboarding_session_id() -> str:
    return f"vibe_int_{uuid.uuid4().hex[:14]}"


async def screen_generated_output(
    vibe_engine: VibeMultiAgentEngine,
    text: str,
    *,
    actor: str,
    fallback_safe_text: str,
) -> tuple[str, ModerationVerdict]:
    """Mandatory safety check on uncensored model outputs before user/match exposure."""
    verdict = await vibe_engine.moderate_text(text, actor=actor)
    if verdict.decision == "block":
        return fallback_safe_text, verdict
    return text, verdict
