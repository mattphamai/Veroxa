"""Dual-Vector Semantic Discovery, Curated Daily Slate & Matchmaking endpoints."""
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
    DailySlateResponse,
    DiscoverCandidateOut,
    FeedModeFilter,
    MatchOut,
    SparkRequest,
)
from app.services.qdrant_service import QdrantVibeService, calibrate_vibe_score

router = APIRouter(prefix="/api/v1", tags=["discovery & matches"])


def _build_explainable_fields(
    viewer_prof: Profile,
    cand_prof: Profile,
    latest_post: str | None,
    latest_voice_transcript: str | None,
    *,
    fwd_sim: float,
    rev_sim: float,
    bidir_sim: float,
    rerank_score: float,
) -> dict:
    v_dna = viewer_prof.vibe_dna_json or {}
    c_dna = cand_prof.vibe_dna_json or {}

    v_tags = {t.lower(): t for t in (viewer_prof.vibe_tags or [])}
    shared_tags = [t for t in (cand_prof.vibe_tags or []) if t.lower() in v_tags]

    v_vals = {v.lower(): v for v in (v_dna.get("core_values") or [])}
    shared_values = [
        v for v in (c_dna.get("core_values") or []) if v.lower() in v_vals
    ]
    if not shared_values and c_dna.get("core_values"):
        shared_values = list(c_dna["core_values"])[:2]

    c_cadence = str(c_dna.get("communication_cadence") or "").strip()
    v_cadence = str(v_dna.get("communication_cadence") or "").strip()
    if c_cadence and v_cadence:
        complementary_cadence = f"Both prefer real momentum — {c_cadence}"
    elif c_cadence:
        complementary_cadence = c_cadence
    else:
        complementary_cadence = "Low-pressure voice notes -> concrete local hangout"

    hooks: list[str] = []
    excerpts = list(c_dna.get("opted_in_excerpts") or [])
    if latest_voice_transcript:
        hooks.append(f"Voice note: \"{latest_voice_transcript[:135]}\"")
    elif excerpts:
        hooks.append(f"Voice interview: \"{excerpts[0][:135]}\"")
    if c_dna.get("humor_style"):
        hooks.append(f"Humor dynamic: {c_dna['humor_style']}")
    if latest_post and not latest_voice_transcript:
        hooks.append(f"Active local plan: {latest_post[:125]}")
    if not hooks and cand_prof.vibe_prompts:
        first_p = cand_prof.vibe_prompts[0]
        hooks.append(
            f"{first_p.get('question', 'Vibe')}: \"{first_p.get('answer', '')[:115]}\""
        )

    anchor = (
        ", ".join(shared_tags[:2])
        if shared_tags
        else (", ".join(shared_values[:2]) or cand_prof.looking_for)
    )
    explanation = (
        f"Mutual dual-vector click ({int(round(fwd_sim * 100))}% your desired -> their vibe, "
        f"{int(round(rev_sim * 100))}% their desired -> your vibe) anchored on {anchor}."
    )

    return {
        "shared_tags": shared_tags,
        "my_desired_to_their_actual": fwd_sim,
        "their_desired_to_my_actual": rev_sim,
        "bidirectional_cosine": bidir_sim,
        "rerank_score": rerank_score,
        "shared_values": shared_values,
        "complementary_cadence": complementary_cadence,
        "voice_grounded_hooks": hooks[:3],
        "match_explanation": explanation,
    }


async def _fetch_latest_posts_and_voice(
    session: AsyncSession, uids: list[str]
) -> tuple[dict[str, str], dict[str, str]]:
    if not uids:
        return {}, {}
    post_rows = (
        await session.execute(
            select(VibePost)
            .where(VibePost.author_id.in_(uids))
            .order_by(VibePost.created_at.desc())
        )
    ).scalars().all()
    latest_post: dict[str, str] = {}
    latest_voice: dict[str, str] = {}
    for p in post_rows:
        if p.author_id not in latest_post:
            title_prefix = f"{p.hangout_title} — " if p.hangout_title else ""
            latest_post[p.author_id] = f"{title_prefix}{p.content}"[:200]
        if p.voice_transcript and p.author_id not in latest_voice:
            latest_voice[p.author_id] = p.voice_transcript[:200]
    return latest_post, latest_voice


@router.get("/discover/slate", response_model=DailySlateResponse)
async def get_daily_curated_slate(
    mode: FeedModeFilter = Query(default="dating"),
    city: str | None = Query(default=None),
    slate_size: int = Query(default=4, ge=1, le=6),
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> DailySlateResponse:
    """Anti-swipe curated Daily Slate ranked by Dual-Vector bidirectional fit + BM25 RRF + Cross-Encoder."""
    _viewer_user, viewer_prof = await fetch_profile_bundle(session, current_user_id)
    v_dna = viewer_prof.vibe_dna_json or {}
    actual_doc = qdrant.build_profile_document(
        display_name=viewer_prof.display_name,
        bio=viewer_prof.bio,
        vibe_tags=list(viewer_prof.vibe_tags or []),
        vibe_prompts=list(viewer_prof.vibe_prompts or []),
        looking_for=viewer_prof.looking_for,
        status_text=viewer_prof.status_text,
        vibe_dna=v_dna,
    )
    desired_doc = qdrant.build_desired_vibe_document(
        looking_for=viewer_prof.looking_for,
        vibe_tags=list(viewer_prof.vibe_tags or []),
        bio=viewer_prof.bio,
        vibe_dna=v_dna,
    )

    hits = qdrant.search_bidirectional_slate(
        viewer_id=current_user_id,
        viewer_actual_doc=actual_doc,
        viewer_desired_doc=desired_doc,
        viewer_tags=list(viewer_prof.vibe_tags or []),
        viewer_values=list(v_dna.get("core_values") or []),
        mode=mode,
        city=city.strip() if city else None,
        slate_size=slate_size,
    )
    if not hits:
        return DailySlateResponse(
            mode=mode,
            slate_size=slate_size,
            anti_scroll_policy="Finite high-signal daily slate — zero infinite swipe feeds, zero opaque Elo scores.",
            candidates=[],
        )

    hit_uids = [h.user_id for h in hits]
    rows = (
        await session.execute(
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .where(User.id.in_(hit_uids))
        )
    ).all()
    by_uid = {u.id: (u, p) for u, p in rows}
    latest_post, latest_voice = await _fetch_latest_posts_and_voice(
        session, hit_uids
    )
    online_map = await redis.online_map(hit_uids)

    candidates: list[DiscoverCandidateOut] = []
    for hit in hits:
        if hit.user_id not in by_uid:
            continue
        u, p = by_uid[hit.user_id]
        explained = _build_explainable_fields(
            viewer_prof,
            p,
            latest_post.get(u.id),
            latest_voice.get(u.id),
            fwd_sim=hit.my_desired_to_their_actual,
            rev_sim=hit.their_desired_to_my_actual,
            bidir_sim=hit.bidirectional_cosine,
            rerank_score=hit.rerank_score,
        )
        bonus_overlap = len(explained["shared_tags"]) + len(
            explained["shared_values"]
        )
        vibe_score = calibrate_vibe_score(
            hit.bidirectional_cosine, bonus_overlap
        )
        candidates.append(
            DiscoverCandidateOut(
                profile=to_profile_out(u, p, online=online_map.get(u.id, False)),
                vector_score=hit.bidirectional_cosine,
                vibe_score=vibe_score,
                highlight_post=latest_post.get(u.id),
                **explained,
            )
        )

    return DailySlateResponse(
        mode=mode,
        slate_size=slate_size,
        anti_scroll_policy="Finite high-signal daily slate — zero infinite swipe feeds, zero opaque Elo scores.",
        candidates=candidates,
    )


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
    if not q.strip():
        slate = await get_daily_curated_slate(
            mode=mode,
            city=city,
            slate_size=min(6, top_k),
            current_user_id=current_user_id,
            session=session,
            redis=redis,
            qdrant=qdrant,
        )
        return slate.candidates

    query_text = q.strip()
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
    latest_post, latest_voice = await _fetch_latest_posts_and_voice(
        session, hit_uids
    )
    online_map = await redis.online_map(hit_uids)

    candidates: list[DiscoverCandidateOut] = []
    for hit in hits:
        if hit.user_id not in by_uid:
            continue
        u, p = by_uid[hit.user_id]
        explained = _build_explainable_fields(
            viewer_prof,
            p,
            latest_post.get(u.id),
            latest_voice.get(u.id),
            fwd_sim=hit.vector_score,
            rev_sim=hit.vector_score,
            bidir_sim=hit.vector_score,
            rerank_score=hit.rrf_score,
        )
        vibe_score = calibrate_vibe_score(
            hit.vector_score, len(explained["shared_tags"])
        )
        candidates.append(
            DiscoverCandidateOut(
                profile=to_profile_out(
                    u, p, online=online_map.get(u.id, False)
                ),
                vector_score=hit.vector_score,
                vibe_score=vibe_score,
                highlight_post=latest_post.get(u.id),
                **explained,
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
