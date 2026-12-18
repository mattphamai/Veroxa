"""FastAPI endpoints for Roxa's 3-Node LangGraph Multi-Agent Vibe Engine."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.vibe_graph import VibeMultiAgentEngine, VibePersonContext
from app.api.deps import fetch_profile_bundle, get_db, get_qdrant, get_redis
from app.core.redis_service import RedisService
from app.core.security import require_current_user_id
from app.models.entities import Match, Message, VibePost
from app.schemas.ai import (
    CompatibilityReport,
    IcebreakerPack,
    ModerationVerdict,
    VibeTagSuggestion,
)
from app.services.qdrant_service import QdrantVibeService
from app.services.voice_vibe import synthesize_spoken_reply

router = APIRouter(prefix="/api/v1/ai", tags=["multi-agent vibe engine"])


class NodeRoutingStepOut(BaseModel):
    node: str
    task_tier: str
    provider: str
    model: str
    latency_ms: int
    attempts: int
    fallback_used: bool
    failed_attempts: list[str] = Field(default_factory=list)


class CompatibilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: str = Field(min_length=2, max_length=64)
    force_refresh: bool = False


class CompatibilityResponse(BaseModel):
    target_user_id: str
    vector_score: float
    report: CompatibilityReport
    cached: bool = False
    routing: list[NodeRoutingStepOut] = Field(default_factory=list)


class WingmanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: str = Field(min_length=2, max_length=64)
    match_id: str | None = Field(default=None, max_length=64)


class WingmanResponse(BaseModel):
    target_user_id: str
    icebreakers: IcebreakerPack
    moderation: ModerationVerdict
    routing: list[NodeRoutingStepOut]


class FullVibeSuiteResponse(BaseModel):
    target_user_id: str
    vector_score: float
    compatibility: CompatibilityReport
    icebreakers: IcebreakerPack
    moderation: ModerationVerdict
    routing: list[NodeRoutingStepOut]


class ModerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=2000)


class ModerateResponse(BaseModel):
    moderation: ModerationVerdict
    routing: list[NodeRoutingStepOut]


class TagRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=2, max_length=1200)


class TagResponse(BaseModel):
    suggestion: VibeTagSuggestion
    routing: NodeRoutingStepOut


class VoiceOpenerPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=4, max_length=360)


class VoiceOpenerPreviewResponse(BaseModel):
    transcript: str
    audio_wav_base64: str
    sample_rate_hz: int
    duration_ms: int
    waveform: list[float]
    moderation: ModerationVerdict


def _get_engine(request: Request) -> VibeMultiAgentEngine:
    return request.app.state.vibe_engine


async def _load_person_context(
    session: AsyncSession, user_id: str
) -> tuple[VibePersonContext, str]:
    _user, prof = await fetch_profile_bundle(session, user_id)
    post_rows = (
        await session.execute(
            select(VibePost)
            .where(VibePost.author_id == user_id)
            .order_by(VibePost.created_at.desc())
            .limit(3)
        )
    ).scalars().all()
    recent_posts = [
        f"{p.hangout_title + ': ' if p.hangout_title else ''}{p.voice_transcript or p.content}"
        for p in post_rows
    ]
    prompts_list = [
        f"{p.get('question', '')} -> {p.get('answer', '')}"
        for p in (prof.vibe_prompts or [])
    ]
    dna = getattr(prof, "vibe_dna_json", None) or {}
    for excerpt in (dna.get("opted_in_excerpts") or [])[:2]:
        prompts_list.append(f"Spoken Vibe Excerpt -> {excerpt}")
    if dna.get("communication_cadence"):
        prompts_list.append(f"Cadence -> {dna['communication_cadence']}")
    if dna.get("core_values"):
        prompts_list.append(f"Values -> {', '.join(dna['core_values'])}")
    ctx: VibePersonContext = {
        "user_id": user_id,
        "display_name": prof.display_name,
        "age": prof.age,
        "neighborhood": prof.neighborhood,
        "bio": prof.bio,
        "vibe_tags": list(prof.vibe_tags or []),
        "vibe_prompts": prompts_list,
        "recent_posts": recent_posts,
        "looking_for": prof.looking_for,
    }
    doc_blob = f"{prof.display_name}. {prof.bio} {' '.join(prof.vibe_tags or [])} {' '.join(prompts_list)} {' '.join(recent_posts)}"
    return ctx, doc_blob


@router.post("/compatibility", response_model=CompatibilityResponse)
async def analyze_compatibility(
    body: CompatibilityRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
    engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> CompatibilityResponse:
    if body.target_user_id == current_user_id:
        raise HTTPException(
            status_code=400, detail="Cannot run compatibility with yourself."
        )

    pair_key = ":".join(sorted([current_user_id, body.target_user_id]))
    cache_key = f"compat:{pair_key}"
    if not body.force_refresh:
        cached = await redis.get_json(cache_key)
        if cached is not None:
            return CompatibilityResponse(
                target_user_id=body.target_user_id,
                vector_score=float(cached["vector_score"]),
                report=CompatibilityReport.model_validate(cached["report"]),
                cached=True,
                routing=[],
            )

    ctx_a, doc_a = await _load_person_context(session, current_user_id)
    ctx_b, doc_b = await _load_person_context(session, body.target_user_id)
    vec_sim = qdrant.pair_similarity(doc_a, doc_b)

    result = await engine.invoke(
        {
            "workflow_mode": "compatibility_only",
            "actor": current_user_id,
            "user_a": ctx_a,
            "user_b": ctx_b,
            "vector_similarity": vec_sim,
        }
    )
    report = CompatibilityReport.model_validate(result["compatibility"])
    steps = [
        NodeRoutingStepOut.model_validate(s)
        for s in (result.get("routing_steps") or [])
    ]

    # Persist compatibility report onto existing Match row if present
    match_row = (
        await session.execute(
            select(Match).where(
                or_(
                    (Match.user_a_id == current_user_id)
                    & (Match.user_b_id == body.target_user_id),
                    (Match.user_a_id == body.target_user_id)
                    & (Match.user_b_id == current_user_id),
                )
            )
        )
    ).scalar_one_or_none()
    if match_row is not None:
        match_row.compatibility_json = report.model_dump()
        match_row.vector_score = vec_sim
        await session.commit()

    await redis.set_json(
        cache_key,
        {"vector_score": vec_sim, "report": report.model_dump()},
        ttl_seconds=300,
    )
    return CompatibilityResponse(
        target_user_id=body.target_user_id,
        vector_score=vec_sim,
        report=report,
        cached=False,
        routing=steps,
    )


@router.post("/wingman", response_model=WingmanResponse)
async def generate_wingman_icebreakers(
    body: WingmanRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> WingmanResponse:
    ctx_a, _ = await _load_person_context(session, current_user_id)
    ctx_b, _ = await _load_person_context(session, body.target_user_id)

    chat_history: list[str] = []
    compat_dict = None
    if body.match_id:
        match_row = (
            await session.execute(select(Match).where(Match.id == body.match_id))
        ).scalar_one_or_none()
        if match_row is not None:
            compat_dict = match_row.compatibility_json
            msg_rows = (
                await session.execute(
                    select(Message)
                    .where(Message.match_id == body.match_id)
                    .order_by(Message.created_at.desc())
                    .limit(6)
                )
            ).scalars().all()
            names = {
                current_user_id: ctx_a["display_name"],
                body.target_user_id: ctx_b["display_name"],
            }
            chat_history = [
                f"{names.get(m.sender_id, m.sender_id)}: {m.content}"
                for m in reversed(msg_rows)
            ]

    result = await engine.invoke(
        {
            "workflow_mode": "wingman",
            "actor": current_user_id,
            "user_a": ctx_a,
            "user_b": ctx_b,
            "compatibility": compat_dict,
            "chat_history": chat_history,
        }
    )
    return WingmanResponse(
        target_user_id=body.target_user_id,
        icebreakers=IcebreakerPack.model_validate(result["icebreakers"]),
        moderation=ModerationVerdict.model_validate(result["moderation"]),
        routing=[
            NodeRoutingStepOut.model_validate(s)
            for s in (result.get("routing_steps") or [])
        ],
    )


@router.post("/suite", response_model=FullVibeSuiteResponse)
async def run_full_multi_agent_suite(
    body: CompatibilityRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    qdrant: QdrantVibeService = Depends(get_qdrant),
    engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> FullVibeSuiteResponse:
    ctx_a, doc_a = await _load_person_context(session, current_user_id)
    ctx_b, doc_b = await _load_person_context(session, body.target_user_id)
    vec_sim = qdrant.pair_similarity(doc_a, doc_b)

    result = await engine.invoke(
        {
            "workflow_mode": "full",
            "actor": current_user_id,
            "user_a": ctx_a,
            "user_b": ctx_b,
            "vector_similarity": vec_sim,
        }
    )
    return FullVibeSuiteResponse(
        target_user_id=body.target_user_id,
        vector_score=vec_sim,
        compatibility=CompatibilityReport.model_validate(result["compatibility"]),
        icebreakers=IcebreakerPack.model_validate(result["icebreakers"]),
        moderation=ModerationVerdict.model_validate(result["moderation"]),
        routing=[
            NodeRoutingStepOut.model_validate(s)
            for s in (result.get("routing_steps") or [])
        ],
    )


@router.post("/moderate", response_model=ModerateResponse)
async def moderate_content(
    body: ModerateRequest,
    current_user_id: str = Depends(require_current_user_id),
    engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> ModerateResponse:
    result = await engine.invoke(
        {
            "workflow_mode": "moderate_only",
            "actor": current_user_id,
            "content_to_moderate": body.content,
        }
    )
    return ModerateResponse(
        moderation=ModerationVerdict.model_validate(result["moderation"]),
        routing=[
            NodeRoutingStepOut.model_validate(s)
            for s in (result.get("routing_steps") or [])
        ],
    )


@router.post("/tags", response_model=TagResponse)
async def auto_suggest_tags(
    body: TagRequest,
    _current_user_id: str = Depends(require_current_user_id),
    engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> TagResponse:
    suggestion, step = await engine.suggest_tags(body.content)
    return TagResponse(
        suggestion=suggestion,
        routing=NodeRoutingStepOut.model_validate(step),
    )


@router.post("/wingman/voice-opener", response_model=VoiceOpenerPreviewResponse)
async def preview_wingman_voice_opener(
    body: VoiceOpenerPreviewRequest,
    request: Request,
    current_user_id: str = Depends(require_current_user_id),
    engine: VibeMultiAgentEngine = Depends(_get_engine),
) -> VoiceOpenerPreviewResponse:
    """Synthesize a 16 kHz WAV voice-note opener after mandatory safety moderation."""
    verdict = await engine.moderate_text(body.text, actor=current_user_id)
    if verdict.decision == "block":
        raise HTTPException(
            status_code=422,
            detail=f"Voice opener blocked by Roxa Safety Guard: {verdict.reason}",
        )
    synth = synthesize_spoken_reply(
        body.text, tts_local_url=request.app.state.settings.tts_local_url
    )
    return VoiceOpenerPreviewResponse(
        transcript=body.text.strip(),
        audio_wav_base64=synth["audio_wav_base64"],
        sample_rate_hz=synth["sample_rate_hz"],
        duration_ms=synth["duration_ms"],
        waveform=synth["waveform"],
        moderation=verdict,
    )
