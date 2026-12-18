"""Voice-First Onboarding ('Zero Typing' Spoken Vibe Interview) REST & WebSocket API."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.vibe_graph import VibeMultiAgentEngine
from app.api.deps import (
    build_and_upsert_user_vibe,
    fetch_profile_bundle,
    get_db,
    get_qdrant,
    get_redis,
    to_profile_out,
)
from app.core.redis_service import RedisService
from app.core.security import decode_access_token, require_current_user_id
from app.schemas.api import (
    FeedModeFilter,
    OnboardingCompleteRequest,
    OnboardingCompleteResponse,
    OnboardingSessionOut,
    OnboardingStartRequest,
    OnboardingTurnRequest,
    OnboardingTurnResponse,
)
from app.services.qdrant_service import QdrantVibeService
from app.services.voice_onboarding import (
    build_opening_greeting,
    clear_onboarding_session,
    decode_and_transcribe_turn,
    extract_vibe_dna_sync,
    load_onboarding_session,
    new_onboarding_session_id,
    save_onboarding_session,
    screen_generated_output,
    stream_interviewer_reply,
)
from app.services.voice_vibe import VoiceInputError, synthesize_spoken_reply

router = APIRouter(tags=["voice onboarding"])


def _get_engine(request: Request) -> VibeMultiAgentEngine:
    return request.app.state.vibe_engine


async def _finalize_vibe_dna_and_persist(
    *,
    app_state: Any,
    session: AsyncSession,
    redis: RedisService,
    qdrant: QdrantVibeService,
    user_id: str,
    session_id: str,
    sess_data: dict[str, Any],
    store_audio_consent: bool,
    store_excerpts_consent: bool,
) -> OnboardingCompleteResponse:
    settings = app_state.settings
    vibe_engine: VibeMultiAgentEngine = app_state.vibe_engine
    user, profile = await fetch_profile_bundle(session, user_id)

    user_answers = [
        t["text"]
        for t in (sess_data.get("turns") or [])
        if t.get("role") == "user" and t.get("text")
    ]
    if not user_answers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Record at least one spoken answer before completing onboarding.",
        )

    mode = str(sess_data.get("mode") or "dating")
    dna, meta = await asyncio.to_thread(
        extract_vibe_dna_sync,
        settings,
        speaker_name=profile.display_name,
        mode=mode,
        user_answers=user_answers,
        store_excerpts_consent=store_excerpts_consent,
    )

    # Mandatory moderation gate on generated uncensored model outputs before saving!
    combined_profile_output = (
        f"{dna.persona_headline}. {dna.synthesized_bio} "
        f"{dna.who_i_am_summary} {dna.who_i_vibe_with_summary}"
    )
    verdict = await vibe_engine.moderate_text(combined_profile_output, actor=user_id)
    if verdict.decision == "block":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Onboarding profile blocked by Roxa Safety Guard: {verdict.reason}",
        )

    profile.bio = dna.synthesized_bio
    profile.vibe_tags = list(dna.vibe_tags)
    profile.looking_for = dna.who_i_vibe_with_summary[:250]
    profile.status_text = dna.persona_headline[:195]
    profile.vibe_dna_json = dna.model_dump()
    if profile.current_mode not in ("both", mode):
        profile.current_mode = "both"

    await session.commit()
    await session.refresh(profile)

    # Embed BOTH 'Who I Am' and 'Who I Vibe With' vectors into Qdrant `roxa_vibes`
    await build_and_upsert_user_vibe(session, qdrant, user_id)
    await clear_onboarding_session(redis, session_id)
    await redis.invalidate_prefix("feed:")
    await redis.invalidate_prefix("compat:")
    await redis.mark_online(user_id)

    raw_retained = bool(
        store_audio_consent
        and sess_data.get("any_audio_uploaded")
        and not settings.voice_local_only
    )
    return OnboardingCompleteResponse(
        session_id=session_id,
        profile=to_profile_out(user, profile, online=True),
        vibe_dna=dna,
        dual_vectors_indexed=True,
        raw_audio_retained=raw_retained,
        provider=meta.provider,
        model=meta.model,
        latency_ms=meta.latency_ms,
    )


@router.post("/api/v1/onboarding/session", response_model=OnboardingSessionOut)
async def start_onboarding_session(
    body: OnboardingStartRequest,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> OnboardingSessionOut:
    settings = request.app.state.settings
    _user, profile = await fetch_profile_bundle(session, current_user_id)
    session_id = new_onboarding_session_id()
    greeting = build_opening_greeting(profile.display_name, body.mode, settings)

    await save_onboarding_session(
        redis,
        session_id,
        {
            "session_id": session_id,
            "user_id": current_user_id,
            "mode": body.mode,
            "turns": [{"role": "assistant", "text": greeting["interviewer_text"]}],
            "any_audio_uploaded": False,
        },
    )
    return OnboardingSessionOut(
        session_id=session_id,
        mode=body.mode,
        **greeting,
    )


@router.post("/api/v1/onboarding/turn", response_model=OnboardingTurnResponse)
async def submit_onboarding_turn(
    body: OnboardingTurnRequest,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    vibe_engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> OnboardingTurnResponse:
    settings = request.app.state.settings
    sess_data = await load_onboarding_session(redis, body.session_id)
    if sess_data is None or sess_data.get("user_id") != current_user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Onboarding session not found or expired.",
        )

    try:
        decoded = decode_and_transcribe_turn(
            audio_wav_base64=body.audio_wav_base64,
            transcript_hint=body.transcript,
            settings=settings,
            store_audio_consent=body.store_audio_consent,
        )
    except VoiceInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    user_transcript = decoded["transcript"]
    # Mandatory moderation gate on incoming spoken transcript
    mod_verdict = await vibe_engine.moderate_text(
        user_transcript, actor=current_user_id
    )
    if mod_verdict.decision == "block":
        raise HTTPException(
            status_code=422,
            detail=f"Voice turn blocked by Roxa Safety Guard: {mod_verdict.reason}",
        )

    _user, profile = await fetch_profile_bundle(session, current_user_id)
    turns: list[dict[str, str]] = list(sess_data.get("turns") or [])
    turns.append({"role": "user", "text": user_transcript})
    user_turn_index = sum(1 for t in turns if t["role"] == "user")

    def _collect_stream() -> tuple[str, str, int]:
        token_iter, prov, t0 = stream_interviewer_reply(
            settings,
            speaker_name=profile.display_name,
            mode=str(sess_data.get("mode", "dating")),
            turns=turns,
        )
        chunks: list[str] = []
        ttft: int | None = None
        for piece in token_iter:
            if ttft is None:
                ttft = max(1, round((time.perf_counter() - t0) * 1000))
            chunks.append(piece)
        full = "".join(chunks).strip()
        return full, prov, (ttft or max(1, round((time.perf_counter() - t0) * 1000)))

    raw_reply, provider_name, ttft_ms = await asyncio.to_thread(_collect_stream)
    safe_reply, _out_verdict = await screen_generated_output(
        vibe_engine,
        raw_reply,
        actor=current_user_id,
        fallback_safe_text="Got it — tell me a bit more about the kind of energy and people you click with most.",
    )
    turns.append({"role": "assistant", "text": safe_reply})
    sess_data["turns"] = turns
    if body.audio_wav_base64:
        sess_data["any_audio_uploaded"] = True
    await save_onboarding_session(redis, body.session_id, sess_data)

    tts = synthesize_spoken_reply(safe_reply, tts_local_url=settings.tts_local_url)
    return OnboardingTurnResponse(
        session_id=body.session_id,
        turn_index=user_turn_index,
        target_turns=3,
        ready_to_complete=user_turn_index >= 3,
        user_transcript=user_transcript,
        stripped_control_tokens=decoded["stripped_tokens"],
        raw_audio_retained=decoded["raw_audio_retained"],
        interviewer_text=safe_reply,
        audio_wav_base64=tts["audio_wav_base64"],
        sample_rate_hz=tts["sample_rate_hz"],
        duration_ms=tts["duration_ms"],
        waveform=tts["waveform"],
        provider=provider_name,
        ttft_ms=ttft_ms,
        moderation_decision=mod_verdict.decision,
    )


@router.post("/api/v1/onboarding/complete", response_model=OnboardingCompleteResponse)
async def complete_onboarding_session(
    body: OnboardingCompleteRequest,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> OnboardingCompleteResponse:
    sess_data = await load_onboarding_session(redis, body.session_id)
    if sess_data is None or sess_data.get("user_id") != current_user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Onboarding session not found or expired.",
        )
    return await _finalize_vibe_dna_and_persist(
        app_state=request.app.state,
        session=session,
        redis=redis,
        qdrant=qdrant,
        user_id=current_user_id,
        session_id=body.session_id,
        sess_data=sess_data,
        store_audio_consent=body.store_audio_consent,
        store_excerpts_consent=body.store_excerpts_consent,
    )


@router.websocket("/ws/onboarding/interview")
async def websocket_voice_onboarding(
    websocket: WebSocket,
    mode: FeedModeFilter = Query(default="dating"),
    user_id: str | None = Query(default=None),
    token: str | None = Query(default=None),
) -> None:
    """Real-time spoken Vibe Interview WebSocket (16 kHz WAV -> streaming tokens -> TTS -> Dual-Vector Qdrant)."""
    app = websocket.app
    settings = app.state.settings
    redis: RedisService = app.state.redis
    qdrant: QdrantVibeService = app.state.qdrant
    vibe_engine: VibeMultiAgentEngine = app.state.vibe_engine
    session_factory = app.state.session_factory

    resolved_uid = user_id
    if token:
        try:
            resolved_uid = decode_access_token(token, settings)
        except HTTPException:
            await websocket.close(code=1008)
            return
    if not resolved_uid:
        resolved_uid = getattr(app.state, "default_demo_user_id", None)
    if not resolved_uid:
        await websocket.close(code=1008)
        return

    async with session_factory() as db_sess:
        try:
            _u, profile = await fetch_profile_bundle(db_sess, resolved_uid)
            speaker_name = profile.display_name
        except HTTPException:
            await websocket.close(code=1008)
            return

    await websocket.accept()
    session_id = new_onboarding_session_id()
    greeting = build_opening_greeting(speaker_name, mode, settings)
    sess_data: dict[str, Any] = {
        "session_id": session_id,
        "user_id": resolved_uid,
        "mode": mode,
        "turns": [{"role": "assistant", "text": greeting["interviewer_text"]}],
        "any_audio_uploaded": False,
    }
    await save_onboarding_session(redis, session_id, sess_data)
    await websocket.send_json(
        {
            "type": "interviewer_turn",
            "session_id": session_id,
            "mode": mode,
            "ready_to_complete": False,
            **greeting,
        }
    )

    try:
        while True:
            msg = await websocket.receive_json()
            evt_type = str(msg.get("type", "voice_turn")).lower()
            if evt_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            if evt_type == "voice_turn":
                store_audio_consent = bool(msg.get("store_audio_consent", False))
                try:
                    decoded = decode_and_transcribe_turn(
                        audio_wav_base64=msg.get("audio_wav_base64"),
                        transcript_hint=msg.get("transcript"),
                        settings=settings,
                        store_audio_consent=store_audio_consent,
                    )
                except VoiceInputError as exc:
                    await websocket.send_json({"type": "error", "detail": str(exc)})
                    continue

                transcript = decoded["transcript"]
                verdict = await vibe_engine.moderate_text(
                    transcript, actor=resolved_uid
                )
                if verdict.decision == "block":
                    await websocket.send_json(
                        {
                            "type": "moderation_blocked",
                            "reason": verdict.reason,
                            "categories": verdict.categories,
                        }
                    )
                    continue

                sess_data["turns"].append({"role": "user", "text": transcript})
                if msg.get("audio_wav_base64"):
                    sess_data["any_audio_uploaded"] = True
                turn_idx = sum(
                    1 for t in sess_data["turns"] if t["role"] == "user"
                )

                token_iter, prov_name, t0 = await asyncio.to_thread(
                    stream_interviewer_reply,
                    settings,
                    speaker_name=speaker_name,
                    mode=mode,
                    turns=list(sess_data["turns"]),
                )
                pieces: list[str] = []
                ttft_ms: int | None = None
                for piece in token_iter:
                    if ttft_ms is None:
                        ttft_ms = max(1, round((time.perf_counter() - t0) * 1000))
                    pieces.append(piece)
                    await websocket.send_json(
                        {"type": "token", "turn_index": turn_idx, "delta": piece}
                    )

                full_reply = "".join(pieces).strip()
                safe_reply, _ = await screen_generated_output(
                    vibe_engine,
                    full_reply,
                    actor=resolved_uid,
                    fallback_safe_text="Love that context — tell me what kind of energy you vibe with best.",
                )
                sess_data["turns"].append({"role": "assistant", "text": safe_reply})
                await save_onboarding_session(redis, session_id, sess_data)
                tts = synthesize_spoken_reply(
                    safe_reply, tts_local_url=settings.tts_local_url
                )
                await websocket.send_json(
                    {
                        "type": "interviewer_turn",
                        "session_id": session_id,
                        "turn_index": turn_idx,
                        "target_turns": 3,
                        "ready_to_complete": turn_idx >= 3,
                        "user_transcript": transcript,
                        "raw_audio_retained": decoded["raw_audio_retained"],
                        "interviewer_text": safe_reply,
                        "provider": prov_name,
                        "ttft_ms": ttft_ms or 1,
                        **tts,
                    }
                )
            elif evt_type == "finalize":
                async with session_factory() as db_sess:
                    try:
                        completed = await _finalize_vibe_dna_and_persist(
                            app_state=app.state,
                            session=db_sess,
                            redis=redis,
                            qdrant=qdrant,
                            user_id=resolved_uid,
                            session_id=session_id,
                            sess_data=sess_data,
                            store_audio_consent=bool(
                                msg.get("store_audio_consent", False)
                            ),
                            store_excerpts_consent=bool(
                                msg.get("store_excerpts_consent", True)
                            ),
                        )
                    except HTTPException as exc:
                        await websocket.send_json(
                            {"type": "error", "detail": exc.detail}
                        )
                        continue
                await websocket.send_json(
                    {
                        "type": "onboarding_complete",
                        "result": completed.model_dump(mode="json"),
                    }
                )
    except WebSocketDisconnect:
        pass
