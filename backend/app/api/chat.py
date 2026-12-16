"""Real-time 1-on-1 Chat (REST + WebSockets + Typing Indicators + AI Recap)."""
from __future__ import annotations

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
from app.core.security import decode_access_token, require_current_user_id
from app.models.entities import Match, Message
from app.schemas.api import ChatRecapResponse, MessageCreateRequest, MessageOut
from app.services.summarize import summarize_chat_thread
from app.services.ws_manager import ConnectionManager

router = APIRouter(tags=["real-time chat"])

_TOXIC_PATTERNS = re.compile(
    r"\b(kill yourself|send crypto|wire transfer|whatsapp\s*\+\d{6,}|hate speech)\b",
    re.IGNORECASE,
)


def _baseline_safety_screen(text: str) -> tuple[str, str]:
    """Fast synchronous guardrail (upgraded by LangGraph Safety Agent in Checkpoint 3)."""
    if _TOXIC_PATTERNS.search(text):
        return "blocked", "Blocked toxic or scam pattern."
    return "clean", "Allowed."


def _to_message_out(msg: Message) -> MessageOut:
    return MessageOut(
        id=msg.id,
        match_id=msg.match_id,
        sender_id=msg.sender_id,
        content=msg.content,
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
) -> tuple[Message | None, str, str]:
    """Run safety moderation (LangGraph moderator if mounted, else baseline) and persist."""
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

    msg = Message(
        match_id=match_id,
        sender_id=sender_id,
        content=content.strip(),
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
    msg, _mod_status, reason = await _screen_and_persist_message(
        app_state=request.app.state,
        session=session,
        match_id=match_id,
        sender_id=current_user_id,
        content=body.content,
        is_ai_icebreaker=body.is_ai_icebreaker,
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
            elif event_type == "message":
                text = str(data.get("content", "")).strip()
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
