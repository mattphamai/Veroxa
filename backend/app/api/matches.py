"""Semantic Vector Discovery (Qdrant + BM25 RRF) & Matchmaking endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    fetch_profile_bundle,
    get_db,
    get_qdrant,
    get_redis,
    to_profile_out,
)
from app.core.redis_service import RedisService
from app.core.security import require_current_user_id
from app.models.entities import Match, Message, Profile, User, VibePost
from app.schemas.ai import CompatibilityReport
from app.schemas.api import (
    DiscoverCandidateOut,
    FeedModeFilter,
    MatchOut,
    SparkRequest,
)
from app.services.qdrant_service import QdrantVibeService, calibrate_vibe_score

router = APIRouter(prefix="/api/v1", tags=["discovery & matches"])


@router.get("/discover", response_model=list[DiscoverCandidateOut])
async def discover_compatible_people(
    mode: FeedModeFilter = Query(default="dating"),
    city: str | None = Query(default=None),
    q: str = Query(default=""),
    top_k: int = Query(default=10, ge=1, le=30),
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> list[DiscoverCandidateOut]:
    _viewer_user, viewer_prof = await fetch_profile_bundle(session, current_user_id)
    query_text = q.strip() or qdrant.build_profile_document(
        display_name=viewer_prof.display_name,
        bio=viewer_prof.bio,
        vibe_tags=list(viewer_prof.vibe_tags or []),
        vibe_prompts=list(viewer_prof.vibe_prompts or []),
        looking_for=viewer_prof.looking_for,
        status_text=viewer_prof.status_text,
    )

    hits = qdrant.search_profiles(
        viewer_id=current_user_id,
        query_text=query_text,
        mode=mode,
        city=city.strip() if city else None,
        top_k=top_k,
    )
    if not hits:
        return []

    hit_uids = [h.user_id for h in hits]
    rows = (
        await session.execute(
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .where(User.id.in_(hit_uids))
        )
    ).all()
    by_uid = {u.id: (u, p) for u, p in rows}

    # Fetch latest highlight post per candidate
    post_rows = (
        await session.execute(
            select(VibePost)
            .where(VibePost.author_id.in_(hit_uids))
            .order_by(VibePost.created_at.desc())
        )
    ).scalars().all()
    latest_post_by_uid: dict[str, str] = {}
    for p in post_rows:
        if p.author_id not in latest_post_by_uid:
            title_prefix = f"{p.hangout_title} — " if p.hangout_title else ""
            latest_post_by_uid[p.author_id] = f"{title_prefix}{p.content}"[:200]

    online_map = await redis.online_map(hit_uids)
    viewer_tag_map = {t.lower(): t for t in (viewer_prof.vibe_tags or [])}

    candidates: list[DiscoverCandidateOut] = []
    for hit in hits:
        if hit.user_id not in by_uid:
            continue
        u, p = by_uid[hit.user_id]
        shared = [
            t for t in (p.vibe_tags or []) if t.lower() in viewer_tag_map
        ]
        vibe_score = calibrate_vibe_score(hit.vector_score, len(shared))
        candidates.append(
            DiscoverCandidateOut(
                profile=to_profile_out(
                    u, p, online=online_map.get(u.id, False)
                ),
                vector_score=hit.vector_score,
                vibe_score=vibe_score,
                shared_tags=shared,
                highlight_post=latest_post_by_uid.get(u.id),
            )
        )
    return candidates


async def _serialize_match(
    match: Match,
    viewer_id: str,
    session: AsyncSession,
    redis: RedisService,
) -> MatchOut:
    partner_id = (
        match.user_b_id if match.user_a_id == viewer_id else match.user_a_id
    )
    partner_user, partner_prof = await fetch_profile_bundle(session, partner_id)
    _vu, viewer_prof = await fetch_profile_bundle(session, viewer_id)
    online = await redis.is_online(partner_id)

    shared_count = len(
        {t.lower() for t in (viewer_prof.vibe_tags or [])}
        & {t.lower() for t in (partner_prof.vibe_tags or [])}
    )
    compat: CompatibilityReport | None = None
    if match.compatibility_json:
        try:
            compat = CompatibilityReport.model_validate(match.compatibility_json)
        except Exception:
            compat = None

    vibe_score = (
        compat.vibe_score
        if compat is not None
        else calibrate_vibe_score(match.vector_score, shared_count)
    )

    last_msg = (
        await session.execute(
            select(Message.content)
            .where(Message.match_id == match.id)
            .order_by(Message.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    return MatchOut(
        id=match.id,
        mode=match.mode,
        status=match.status,
        vector_score=match.vector_score,
        vibe_score=vibe_score,
        partner=to_profile_out(partner_user, partner_prof, online=online),
        compatibility=compat,
        last_message_preview=last_msg[:140] if last_msg else None,
        created_at=match.created_at,
    )


@router.get("/matches", response_model=list[MatchOut])
async def list_matches(
    mode: str = Query(default="all"),
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> list[MatchOut]:
    stmt = (
        select(Match)
        .where(
            Match.status == "matched",
            or_(
                Match.user_a_id == current_user_id,
                Match.user_b_id == current_user_id,
            ),
        )
        .order_by(Match.created_at.desc())
    )
    if mode in ("dating", "social"):
        stmt = stmt.where(Match.mode == mode)

    matches = list((await session.execute(stmt)).scalars().all())
    return [
        await _serialize_match(m, current_user_id, session, redis)
        for m in matches
    ]


@router.post("/matches/spark", response_model=MatchOut)
async def spark_or_pass(
    body: SparkRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> MatchOut:
    if body.target_user_id == current_user_id:
        raise HTTPException(status_code=400, detail="Cannot spark yourself.")

    _tu, target_prof = await fetch_profile_bundle(session, body.target_user_id)
    _vu, viewer_prof = await fetch_profile_bundle(session, current_user_id)

    existing = (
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

    sim = qdrant.pair_similarity(
        f"{viewer_prof.bio} {' '.join(viewer_prof.vibe_tags or [])}",
        f"{target_prof.bio} {' '.join(target_prof.vibe_tags or [])}",
    )
    new_status = "passed" if body.action == "pass" else "matched"

    if existing is not None:
        existing.status = new_status
        existing.mode = body.mode
        existing.vector_score = sim
        match = existing
    else:
        match = Match(
            user_a_id=current_user_id,
            user_b_id=body.target_user_id,
            mode=body.mode,
            status=new_status,
            initiated_by=current_user_id,
            vector_score=sim,
        )
        session.add(match)

    await session.commit()
    await session.refresh(match)
    return await _serialize_match(match, current_user_id, session, redis)
