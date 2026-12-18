"""Real-time 1-on-1 Chat (REST + WebSockets + Voice Notes + Anti-Ghosting Pacing & Check-In)."""
from __future__ import annotations

import base64
import re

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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import fetch_profile_bundle, get_db, get_redis
from app.core.audit import AuditLog
from app.core.redis_service import RedisService
from app.core.sanitizer import sanitize_user_text
from app.core.security import decode_access_token, require_current_user_id
from app.models.entities import Match, Message
from app.schemas.api import (
    ChatRecapResponse,
    MessageCreateRequest,
    MessageOut,
    PacingSignalResponse,
    VoiceCheckinRequest,
    VoicePreviewResponse,
)
from app.services.summarize import summarize_chat_thread
from app.services.voice_vibe import (
    VoiceInputError,
    inspect_wav,
    synthesize_spoken_reply,
    waveform_bars_for_text,
)
from app.services.ws_manager import ConnectionManager

router = APIRouter(tags=["real-time chat"])

_TOXIC_PATTERNS = re.compile(
    r"\b(kill yourself|send crypto|wire transfer|whatsapp\s*\+\d{6,}|hate speech)\b",
    re.IGNORECASE,
)


def _baseline_safety_screen(text: str) -> tuple[str, str]:
    """Fast synchronous guardrail fallback."""
    if _TOXIC_PATTERNS.search(text):
        return "blocked", "Blocked toxic or scam pattern."
    return "clean", "Allowed."


def _to_message_out(msg: Message) -> MessageOut:
    kind = getattr(msg, "message_kind", None) or "text"
    waveform = (
        waveform_bars_for_text(msg.content) if kind == "voice_note" else None
    )
    return MessageOut(
        id=msg.id,
        match_id=msg.match_id,
        sender_id=msg.sender_id,
        content=msg.content,
        message_kind=kind,
        waveform=waveform,
        is_ai_icebreaker=msg.is_ai_icebreaker,
        moderation_status=msg.moderation_status,
        created_at=msg.created_at,
    )


async def _verify_match_participant(
    session: AsyncSession, match_id: str, user_id: str
) -> Match:
    match = (
        await session.execute(select(Match).where(Match.id == match_id))
    ).scalar_one_or_none()
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found.")
    if user_id not in (match.user_a_id, match.user_b_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a participant in this match.",
        )
    return match


async def _screen_and_persist_message(
    *,
    app_state,
    session: AsyncSession,
    match_id: str,
    sender_id: str,
    content: str,
    is_ai_icebreaker: bool = False,
    message_kind: str = "text",
) -> tuple[Message | None, str, str]:
    """Sanitize, run mandatory safety moderation, and persist chat/voice/check-in message."""
    moderator = getattr(app_state, "moderate_text_fn", None)
    if moderator is not None:
        verdict = await moderator(content, actor=sender_id)
        mod_status = (
            "blocked"
            if verdict.decision == "block"
            else ("flagged" if verdict.decision == "flag" else "clean")
        )
        reason = verdict.reason
    else:
        mod_status, reason = _baseline_safety_screen(content)
        audit_log: AuditLog = app_state.audit_log
        if mod_status != "clean":
            audit_log.record(
                agent="safety_moderation",
                event_type="chat_message",
                decision=mod_status,
                raw_input=content,
                actor=sender_id,
                details={"match_id": match_id, "reason": reason},
            )

    if mod_status == "blocked":
        return None, mod_status, reason

    clean_content = sanitize_user_text(content) or content.strip()
    msg = Message(
        match_id=match_id,
        sender_id=sender_id,
        content=clean_content,
        message_kind=message_kind if message_kind in ("text", "voice_note", "voice_checkin") else "text",
        is_ai_icebreaker=is_ai_icebreaker,
        moderation_status=mod_status,
    )
    session.add(msg)
    await session.commit()
    await session.refresh(msg)
    return msg, mod_status, reason


@router.get("/api/v1/chat/{match_id}/messages", response_model=list[MessageOut])
async def list_messages(
    match_id: str,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> list[MessageOut]:
    await _verify_match_participant(session, match_id, current_user_id)
    rows = (
        await session.execute(
            select(Message)
            .where(Message.match_id == match_id)
            .order_by(Message.created_at.asc())
        )
    ).scalars().all()
    return [_to_message_out(m) for m in rows]


@router.post(
    "/api/v1/chat/{match_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def send_message_rest(
    match_id: str,
    body: MessageCreateRequest,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> MessageOut:
    await _verify_match_participant(session, match_id, current_user_id)

    # Validate optional 16 kHz WAV framing in-memory, then discard raw audio bytes (local-first privacy)
    if body.audio_wav_base64:
        try:
            wav_bytes = base64.b64decode(body.audio_wav_base64, validate=True)
            inspect_wav(wav_bytes)
        except (ValueError, VoiceInputError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid voice note WAV: {exc}") from exc

    msg, _mod_status, reason = await _screen_and_persist_message(
        app_state=request.app.state,
        session=session,
        match_id=match_id,
        sender_id=current_user_id,
        content=body.content,
        is_ai_icebreaker=body.is_ai_icebreaker,
        message_kind=body.message_kind,
    )
    if msg is None:
        raise HTTPException(
            status_code=422,
            detail=f"Message blocked by Roxa Safety Guard: {reason}",
        )
    await redis.mark_online(current_user_id)
    out = _to_message_out(msg)
    ws_manager: ConnectionManager = request.app.state.ws_manager
    await ws_manager.broadcast(
        match_id, {"type": "message", "message": out.model_dump(mode="json")}
    )
    return out


@router.get(
    "/api/v1/chat/{match_id}/messages/{message_id}/voice-preview",
    response_model=VoicePreviewResponse,
)
async def get_message_voice_preview(
    match_id: str,
    message_id: str,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> VoicePreviewResponse:
    await _verify_match_participant(session, match_id, current_user_id)
    msg = (
        await session.execute(
            select(Message).where(
                Message.id == message_id, Message.match_id == match_id
            )
        )
    ).scalar_one_or_none()
    if msg is None:
        raise HTTPException(status_code=404, detail="Message not found.")
    synth = synthesize_spoken_reply(
        msg.content, tts_local_url=request.app.state.settings.tts_local_url
    )
    return VoicePreviewResponse(
        post_id=msg.id,
        transcript=msg.content,
        audio_wav_base64=synth["audio_wav_base64"],
        sample_rate_hz=synth["sample_rate_hz"],
        duration_ms=synth["duration_ms"],
        waveform=synth["waveform"],
    )


@router.get("/api/v1/chat/{match_id}/pacing", response_model=PacingSignalResponse)
async def get_mutual_pacing_signals(
    match_id: str,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> PacingSignalResponse:
    """Compute anti-ghosting mutual pacing signals & voice check-in readiness."""
    match = await _verify_match_participant(session, match_id, current_user_id)
    partner_id = (
        match.user_b_id if match.user_a_id == current_user_id else match.user_a_id
    )
    _, viewer_prof = await fetch_profile_bundle(session, current_user_id)
    _, partner_prof = await fetch_profile_bundle(session, partner_id)

    rows = (
        await session.execute(
            select(Message)
            .where(Message.match_id == match_id)
            .order_by(Message.created_at.asc())
        )
    ).scalars().all()

    viewer_count = sum(1 for m in rows if m.sender_id == current_user_id)
    partner_count = sum(1 for m in rows if m.sender_id == partner_id)
    total = len(rows)

    if total == 0:
        reciprocity = "fresh_match"
    elif rows[-1].sender_id == partner_id and partner_count > viewer_count:
        reciprocity = "your_turn"
    elif rows[-1].sender_id == current_user_id and viewer_count > partner_count + 1:
        reciprocity = "awaiting_reply"
    else:
        reciprocity = "balanced"

    v_dna = viewer_prof.vibe_dna_json or {}
    p_dna = partner_prof.vibe_dna_json or {}
    v_cadence = str(
        v_dna.get("communication_cadence")
        or "Voice notes -> casual local hang within 48h"
    )
    p_cadence = str(
        p_dna.get("communication_cadence")
        or "Low-pressure check-in over endless texting"
    )

    shared_tags = [
        t
        for t in (partner_prof.vibe_tags or [])
        if t.lower() in {x.lower() for x in (viewer_prof.vibe_tags or [])}
    ]
    topic_anchor = (
        shared_tags[0]
        if shared_tags
        else (
            (partner_prof.vibe_tags or ["a quick neighborhood hang"])[0]
        )
    )
    ready_checkin = total >= 2 and viewer_count >= 1 and partner_count >= 1

    partner_first = partner_prof.display_name.split(" ")[0]
    if total == 0:
        nudge = (
            f"Send a 10-second voice-note opener grounded in {partner_first}'s "
            f"{topic_anchor.lower()} vibe — voice notes get 3x less ghosting than 'hey'."
        )
    elif ready_checkin:
        nudge = (
            f"Mutual momentum is warm ({total} messages exchanged). Skip the 5-day texting "
            f"limbo — drop a 5-minute Voice Check-In card to lock in {topic_anchor.lower()}!"
        )
    elif reciprocity == "your_turn":
        nudge = f"{partner_first} left the door open — reply with a quick voice riff or concrete time."
    else:
        nudge = "Give breathing room; healthy pacing beats double-texting marathons."

    return PacingSignalResponse(
        match_id=match_id,
        exchange_count=total,
        viewer_messages=viewer_count,
        partner_messages=partner_count,
        reciprocity_status=reciprocity,  # type: ignore[arg-type]
        ready_for_voice_checkin=ready_checkin,
        viewer_cadence=v_cadence,
        partner_cadence=p_cadence,
        anti_ghosting_nudge=nudge,
        suggested_checkin_topic=f"5-min voice vibe check & quick {topic_anchor.lower()} plan",
    )


@router.post(
    "/api/v1/chat/{match_id}/checkin",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def send_voice_call_checkin_card(
    match_id: str,
    body: VoiceCheckinRequest,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> MessageOut:
    """Drop or accept a low-friction Voice-Call Check-In card (moderated & broadcast via WS)."""
    match = await _verify_match_participant(session, match_id, current_user_id)
    _, sender_prof = await fetch_profile_bundle(session, current_user_id)
    first_name = sender_prof.display_name.split(" ")[0]

    clean_hook = sanitize_user_text(body.topic_hook)
    if body.action == "accept":
        card_text = (
            f"📞 {first_name} accepted the {body.duration_minutes}-min Voice Vibe Check-In! "
            f"{f'Topic: {clean_hook}' if clean_hook else 'Ready to talk live instead of endless texting.'}"
        ).strip()
    else:
        topic_clause = f" around \"{clean_hook}\"" if clean_hook else ""
        card_text = (
            f"📞 {body.duration_minutes}-Min Voice Vibe Check-In{topic_clause} — "
            "zero-pressure quick call to see if the spoken energy clicks before locking an IRL spot."
        )

    msg, _mod_status, reason = await _screen_and_persist_message(
        app_state=request.app.state,
        session=session,
        match_id=match.id,
        sender_id=current_user_id,
        content=card_text,
        is_ai_icebreaker=False,
        message_kind="voice_checkin",
    )
    if msg is None:
        raise HTTPException(
            status_code=422,
            detail=f"Check-in card blocked by Roxa Safety Guard: {reason}",
        )
    await redis.mark_online(current_user_id)
    out = _to_message_out(msg)
    ws_manager: ConnectionManager = request.app.state.ws_manager
    await ws_manager.broadcast(
        match_id, {"type": "message", "message": out.model_dump(mode="json")}
    )
    return out


@router.post("/api/v1/chat/{match_id}/recap", response_model=ChatRecapResponse)
async def recap_chat(
    match_id: str,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
) -> ChatRecapResponse:
    match = await _verify_match_participant(session, match_id, current_user_id)
    _, prof_a = await fetch_profile_bundle(session, match.user_a_id)
    _, prof_b = await fetch_profile_bundle(session, match.user_b_id)
    names = {
        match.user_a_id: prof_a.display_name,
        match.user_b_id: prof_b.display_name,
    }
    rows = (
        await session.execute(
            select(Message)
            .where(Message.match_id == match_id)
            .order_by(Message.created_at.asc())
        )
    ).scalars().all()
    formatted = [
        f"{names.get(m.sender_id, m.sender_id)}: {m.content}" for m in rows
    ]
    recap = summarize_chat_thread(request.app.state.settings, formatted)
    return ChatRecapResponse(
        match_id=match_id,
        summary=recap.summary,
        provider=recap.provider,
        message_count=recap.message_count,
        latency_ms=recap.latency_ms,
    )


@router.websocket("/ws/chat/{match_id}")
async def websocket_chat_endpoint(
    websocket: WebSocket,
    match_id: str,
    user_id: str | None = Query(default=None),
    token: str | None = Query(default=None),
) -> None:
    app = websocket.app
    settings = app.state.settings
    redis: RedisService = app.state.redis
    ws_manager: ConnectionManager = app.state.ws_manager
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

    async with session_factory() as session:
        try:
            await _verify_match_participant(session, match_id, resolved_uid)
        except HTTPException:
            await websocket.close(code=1008)
            return

    await redis.mark_online(resolved_uid)
    await ws_manager.connect(match_id, resolved_uid, websocket)
    try:
        while True:
            data = await websocket.receive_json()
            event_type = str(data.get("type", "message")).lower()
            await redis.mark_online(resolved_uid)

            if event_type == "typing":
                await ws_manager.broadcast(
                    match_id,
                    {
                        "type": "typing",
                        "match_id": match_id,
                        "user_id": resolved_uid,
                        "is_typing": bool(data.get("is_typing", True)),
                    },
                    exclude_ws=websocket,
                )
            elif event_type == "ping":
                await websocket.send_json({"type": "pong"})
            elif event_type in ("message", "voice_note", "voice_checkin"):
                msg_kind = (
                    event_type
                    if event_type in ("voice_note", "voice_checkin")
                    else str(data.get("message_kind", "text"))
                )
                text = str(data.get("content", "")).strip()
                if event_type == "voice_checkin" and not text:
                    dur = int(data.get("duration_minutes", 5))
                    text = f"📞 {dur}-Min Voice Vibe Check-In — down for a quick live voice check instead of endless texting?"
                if not text:
                    continue
                async with session_factory() as session:
                    msg, _mod_status, reason = await _screen_and_persist_message(
                        app_state=app.state,
                        session=session,
                        match_id=match_id,
                        sender_id=resolved_uid,
                        content=text,
                        is_ai_icebreaker=bool(data.get("is_ai_icebreaker", False)),
                        message_kind=msg_kind,
                    )
                if msg is None:
                    await websocket.send_json(
                        {
                            "type": "moderation_blocked",
                            "match_id": match_id,
                            "reason": reason,
                        }
                    )
                    continue
                out = _to_message_out(msg)
                await ws_manager.broadcast(
                    match_id,
                    {"type": "message", "message": out.model_dump(mode="json")},
                )
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(match_id, resolved_uid, websocket)
        await ws_manager.broadcast(
            match_id,
            {
                "type": "presence",
                "match_id": match_id,
                "user_id": resolved_uid,
                "online": False,
            },
        )
