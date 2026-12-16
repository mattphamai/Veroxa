"""Dual-Mode Vibe Feed & Live Local Hangouts CRUD + Voice Vibe audio preview."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    build_and_upsert_user_vibe,
    fetch_profile_bundle,
    get_db,
    get_qdrant,
    get_redis,
    to_profile_out,
)
from app.core.redis_service import RedisService
from app.core.security import require_current_user_id
from app.models.entities import Profile, User, VibePost
from app.schemas.api import (
    FeedModeFilter,
    ReactPostRequest,
    VibePostCreateRequest,
    VibePostOut,
    VoicePreviewResponse,
)
from app.services.qdrant_service import QdrantVibeService, calibrate_vibe_score
from app.services.voice_vibe import synthesize_vibe_preview, waveform_bars_for_text

router = APIRouter(prefix="/api/v1/feed", tags=["vibe feed & hangouts"])


async def _serialize_post(
    post: VibePost,
    users_by_id: dict[str, tuple[User, Profile]],
    online_map: dict[str, bool],
    viewer_id: str,
    viewer_profile: Profile | None,
    qdrant: QdrantVibeService,
) -> VibePostOut:
    author_user, author_profile = users_by_id[post.author_id]
    author_out = to_profile_out(
        author_user, author_profile, online=online_map.get(author_user.id, False)
    )

    joined_ids = list(post.joined_user_ids or [])
    joined_profiles = [
        to_profile_out(
            users_by_id[uid][0],
            users_by_id[uid][1],
            online=online_map.get(uid, False),
        )
        for uid in joined_ids
        if uid in users_by_id
    ]
    spots_left = (
        max(0, post.max_spots - len(joined_ids))
        if post.max_spots is not None
        else None
    )

    raw_reactions: dict[str, list[str]] = dict(post.reactions or {})
    reaction_counts = {emoji: len(uids) for emoji, uids in raw_reactions.items() if uids}
    viewer_reactions = [
        emoji for emoji, uids in raw_reactions.items() if viewer_id in (uids or [])
    ]

    waveform = (
        waveform_bars_for_text(post.voice_transcript or post.content)
        if post.kind == "voice_vibe"
        else None
    )

    vibe_score: int | None = None
    if viewer_profile is not None and post.author_id != viewer_id:
        viewer_tags = {t.lower() for t in (viewer_profile.vibe_tags or [])}
        author_tags = {t.lower() for t in (author_profile.vibe_tags or [])}
        shared = len(viewer_tags & author_tags)
        sim = qdrant.pair_similarity(
            f"{viewer_profile.bio} {' '.join(viewer_profile.vibe_tags or [])}",
            f"{author_profile.bio} {post.content} {' '.join(post.vibe_tags or [])}",
        )
        vibe_score = calibrate_vibe_score(sim, shared)

    post_mode = post.mode if post.mode in ("social", "dating", "both") else "social"
    post_kind = post.kind if post.kind in ("moment", "voice_vibe", "hangout") else "moment"

    return VibePostOut(
        id=post.id,
        mode=post_mode,  # type: ignore[arg-type]
        kind=post_kind,  # type: ignore[arg-type]
        content=post.content,
        media_url=post.media_url,
        vibe_tags=list(post.vibe_tags or []),
        voice_transcript=post.voice_transcript,
        waveform=waveform,
        hangout_title=post.hangout_title,
        location_name=post.location_name,
        hangout_time=post.hangout_time,
        max_spots=post.max_spots,
        joined_count=len(joined_ids),
        spots_left=spots_left,
        viewer_joined=viewer_id in joined_ids,
        joined_profiles=joined_profiles,
        reactions=reaction_counts,
        viewer_reactions=viewer_reactions,
        author=author_out,
        vibe_match_score=vibe_score,
        created_at=post.created_at,
    )


@router.get("", response_model=list[VibePostOut])
async def list_feed(
    response: Response,
    mode: FeedModeFilter = Query(default="dating"),
    kind: str = Query(default="all"),
    q: str = Query(default=""),
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> list[VibePostOut]:
    cache_key = f"feed:{current_user_id}:{mode}:{kind}:{q.strip().lower()}"
    cached = await redis.get_json(cache_key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return [VibePostOut.model_validate(item) for item in cached]

    stmt = (
        select(VibePost)
        .where(VibePost.mode.in_([mode, "both"]))
        .order_by(VibePost.created_at.desc())
    )
    if kind in ("moment", "voice_vibe", "hangout"):
        stmt = stmt.where(VibePost.kind == kind)

    posts = list((await session.execute(stmt)).scalars().all())
    if q.strip():
        needle = q.strip().lower()
        posts = [
            p
            for p in posts
            if needle in p.content.lower()
            or needle in (p.hangout_title or "").lower()
            or needle in (p.location_name or "").lower()
            or any(needle in t.lower() for t in (p.vibe_tags or []))
        ]

    needed_uids = {current_user_id}
    for p in posts:
        needed_uids.add(p.author_id)
        needed_uids.update(p.joined_user_ids or [])

    user_rows = (
        await session.execute(
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .where(User.id.in_(needed_uids))
        )
    ).all()
    users_by_id = {u.id: (u, prof) for u, prof in user_rows}
    online_map = await redis.online_map(list(users_by_id.keys()))
    viewer_prof = users_by_id.get(current_user_id, (None, None))[1]

    out = [
        await _serialize_post(
            p, users_by_id, online_map, current_user_id, viewer_prof, qdrant
        )
        for p in posts
        if p.author_id in users_by_id
    ]
    await redis.set_json(
        cache_key, [item.model_dump(mode="json") for item in out], ttl_seconds=60
    )
    response.headers["X-Cache"] = "MISS"
    return out


@router.post(
    "/posts", response_model=VibePostOut, status_code=status.HTTP_201_CREATED
)
async def create_post(
    body: VibePostCreateRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> VibePostOut:
    user, profile = await fetch_profile_bundle(session, current_user_id)
    joined = [current_user_id] if body.kind == "hangout" else []
    post = VibePost(
        author_id=current_user_id,
        mode=body.mode,
        kind=body.kind,
        content=body.content.strip(),
        media_url=body.media_url,
        vibe_tags=[t.strip() for t in body.vibe_tags if t.strip()],
        voice_transcript=body.voice_transcript,
        hangout_title=body.hangout_title,
        location_name=body.location_name,
        hangout_time=body.hangout_time,
        max_spots=body.max_spots if body.kind == "hangout" else None,
        joined_user_ids=joined,
        reactions={},
    )
    session.add(post)
    await session.commit()
    await session.refresh(post)

    await build_and_upsert_user_vibe(session, qdrant, current_user_id)
    await redis.invalidate_prefix("feed:")

    users_by_id = {user.id: (user, profile)}
    return await _serialize_post(
        post, users_by_id, {user.id: True}, current_user_id, profile, qdrant
    )


@router.post("/posts/{post_id}/react", response_model=VibePostOut)
async def toggle_reaction(
    post_id: str,
    body: ReactPostRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> VibePostOut:
    post = (
        await session.execute(select(VibePost).where(VibePost.id == post_id))
    ).scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found.")

    reactions = {k: list(v) for k, v in (post.reactions or {}).items()}
    bucket = reactions.setdefault(body.emoji, [])
    if current_user_id in bucket:
        bucket.remove(current_user_id)
    else:
        bucket.append(current_user_id)
    post.reactions = reactions
    await session.commit()
    await session.refresh(post)
    await redis.invalidate_prefix("feed:")

    uids = {current_user_id, post.author_id, *(post.joined_user_ids or [])}
    rows = (
        await session.execute(
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .where(User.id.in_(uids))
        )
    ).all()
    users_by_id = {u.id: (u, p) for u, p in rows}
    online_map = await redis.online_map(list(users_by_id.keys()))
    viewer_prof = users_by_id.get(current_user_id, (None, None))[1]
    return await _serialize_post(
        post, users_by_id, online_map, current_user_id, viewer_prof, qdrant
    )


@router.post("/posts/{post_id}/join", response_model=VibePostOut)
async def toggle_join_hangout(
    post_id: str,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> VibePostOut:
    post = (
        await session.execute(select(VibePost).where(VibePost.id == post_id))
    ).scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Hangout post not found.")
    if post.kind != "hangout":
        raise HTTPException(
            status_code=400, detail="Only hangout posts support joining spots."
        )

    joined = list(post.joined_user_ids or [])
    if current_user_id in joined:
        joined.remove(current_user_id)
    else:
        if post.max_spots is not None and len(joined) >= post.max_spots:
            raise HTTPException(status_code=409, detail="This hangout is full.")
        joined.append(current_user_id)

    post.joined_user_ids = joined
    await session.commit()
    await session.refresh(post)
    await redis.invalidate_prefix("feed:")

    uids = {current_user_id, post.author_id, *joined}
    rows = (
        await session.execute(
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .where(User.id.in_(uids))
        )
    ).all()
    users_by_id = {u.id: (u, p) for u, p in rows}
    online_map = await redis.online_map(list(users_by_id.keys()))
    viewer_prof = users_by_id.get(current_user_id, (None, None))[1]
    return await _serialize_post(
        post, users_by_id, online_map, current_user_id, viewer_prof, qdrant
    )


@router.get("/posts/{post_id}/voice-preview", response_model=VoicePreviewResponse)
async def get_voice_preview(
    post_id: str,
    session: AsyncSession = Depends(get_db),
) -> VoicePreviewResponse:
    post = (
        await session.execute(select(VibePost).where(VibePost.id == post_id))
    ).scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found.")
    script = (post.voice_transcript or post.content).strip()
    synth = synthesize_vibe_preview(script)
    return VoicePreviewResponse(
        post_id=post.id,
        transcript=script,
        audio_wav_base64=synth["audio_wav_base64"],
        sample_rate_hz=synth["sample_rate_hz"],
        duration_ms=synth["duration_ms"],
        waveform=synth["waveform"],
    )
