"""Shared FastAPI dependencies, Dual-Vector Qdrant sync, and serialization helpers."""
from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_service import RedisService
from app.models.entities import Profile, User, VibePost
from app.schemas.ai import ExtractedVibeDNA
from app.schemas.api import ProfileOut, VibePromptItem
from app.services.qdrant_service import QdrantVibeService


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_redis(request: Request) -> RedisService:
    return request.app.state.redis


def get_qdrant(request: Request) -> QdrantVibeService:
    return request.app.state.qdrant


def parse_vibe_dna(raw: dict | None) -> ExtractedVibeDNA | None:
    if not raw or not isinstance(raw, dict):
        return None
    try:
        return ExtractedVibeDNA.model_validate(raw)
    except Exception:
        return None


def to_profile_out(user: User, profile: Profile, *, online: bool = False) -> ProfileOut:
    prompts = [
        VibePromptItem(
            question=str(p.get("question", "")),
            answer=str(p.get("answer", "")),
        )
        for p in (profile.vibe_prompts or [])
        if p.get("question") and p.get("answer")
    ]
    mode = (
        profile.current_mode
        if profile.current_mode in ("social", "dating", "both")
        else "both"
    )
    return ProfileOut(
        user_id=user.id,
        handle=user.handle,
        display_name=profile.display_name,
        age=profile.age,
        pronouns=profile.pronouns,
        city=profile.city,
        neighborhood=profile.neighborhood,
        avatar_url=profile.avatar_url,
        cover_gradient=profile.cover_gradient,
        bio=profile.bio,
        vibe_tags=list(profile.vibe_tags or []),
        vibe_prompts=prompts,
        current_mode=mode,  # type: ignore[arg-type]
        looking_for=profile.looking_for,
        status_text=profile.status_text,
        vibe_dna=parse_vibe_dna(getattr(profile, "vibe_dna_json", None)),
        is_verified=profile.is_verified,
        online=online,
    )


async def fetch_profile_bundle(
    session: AsyncSession, user_id: str
) -> tuple[User, Profile]:
    stmt = (
        select(User, Profile)
        .join(Profile, Profile.user_id == User.id)
        .where(User.id == user_id)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile '{user_id}' not found.",
        )
    return row[0], row[1]


async def build_and_upsert_user_vibe(
    session: AsyncSession, qdrant: QdrantVibeService, user_id: str
) -> str:
    """Build a user's 'Who I Am' + 'Who I Vibe With' semantic documents and upsert both to Qdrant."""
    _user, profile = await fetch_profile_bundle(session, user_id)
    posts_rows = (
        await session.execute(
            select(
                VibePost.content,
                VibePost.hangout_title,
                VibePost.voice_transcript,
            )
            .where(VibePost.author_id == user_id)
            .order_by(VibePost.created_at.desc())
            .limit(5)
        )
    ).all()
    recent_posts = [
        f"{title or ''} {content} {voice_tr or ''}".strip()
        for content, title, voice_tr in posts_rows
    ]
    vibe_dna_dict = getattr(profile, "vibe_dna_json", None)
    actual_doc = qdrant.build_profile_document(
        display_name=profile.display_name,
        bio=profile.bio,
        vibe_tags=list(profile.vibe_tags or []),
        vibe_prompts=list(profile.vibe_prompts or []),
        looking_for=profile.looking_for,
        status_text=profile.status_text,
        recent_posts=recent_posts,
        vibe_dna=vibe_dna_dict,
    )
    desired_doc = qdrant.build_desired_vibe_document(
        looking_for=profile.looking_for,
        vibe_tags=list(profile.vibe_tags or []),
        bio=profile.bio,
        vibe_dna=vibe_dna_dict,
    )
    qdrant.upsert_profile(
        user_id=user_id,
        city=profile.city,
        current_mode=profile.current_mode,
        vibe_tags=list(profile.vibe_tags or []),
        document=actual_doc,
        desired_document=desired_doc,
        vibe_dna=vibe_dna_dict,
    )
    return actual_doc


async def sync_all_profiles_to_qdrant(
    session: AsyncSession, qdrant: QdrantVibeService
) -> int:
    uids = list((await session.execute(select(Profile.user_id))).scalars().all())
    for uid in uids:
        await build_and_upsert_user_vibe(session, qdrant, uid)
    return len(uids)
