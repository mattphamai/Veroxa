"""Auth & Profile endpoints (JWT register/login, persona switcher, profile CRUD)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
from app.core.security import (
    create_access_token,
    hash_password,
    require_current_user_id,
    verify_password,
)
from app.models.entities import Profile, User
from app.schemas.api import (
    AuthTokenResponse,
    LoginRequest,
    ProfileOut,
    ProfileUpdateRequest,
    RegisterRequest,
)
from app.services.qdrant_service import QdrantVibeService

router = APIRouter(tags=["auth & profiles"])


@router.post(
    "/api/v1/auth/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    body: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> AuthTokenResponse:
    norm_email = body.email.strip().lower()
    norm_handle = body.handle.strip()
    if not norm_handle.startswith("@"):
        norm_handle = f"@{norm_handle}"

    exists = (
        await session.execute(
            select(User).where(
                (User.email == norm_email) | (User.handle == norm_handle)
            )
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or handle is already registered.",
        )

    user = User(
        email=norm_email,
        handle=norm_handle,
        password_hash=hash_password(body.password),
    )
    session.add(user)
    await session.flush()

    profile = Profile(
        user_id=user.id,
        display_name=body.display_name.strip(),
        age=body.age,
        city=body.city.strip(),
        neighborhood=body.neighborhood.strip(),
        bio=body.bio.strip(),
        vibe_tags=[t.strip() for t in body.vibe_tags if t.strip()],
        current_mode=body.current_mode,
    )
    session.add(profile)
    await session.commit()

    await build_and_upsert_user_vibe(session, qdrant, user.id)
    await redis.mark_online(user.id)
    await redis.invalidate_prefix("feed:")

    token = create_access_token(user.id, request.app.state.settings)
    return AuthTokenResponse(
        access_token=token,
        profile=to_profile_out(user, profile, online=True),
    )


@router.post("/api/v1/auth/login", response_model=AuthTokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> AuthTokenResponse:
    norm_email = body.email.strip().lower()
    user = (
        await session.execute(select(User).where(User.email == norm_email))
    ).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    _u, profile = await fetch_profile_bundle(session, user.id)
    await redis.mark_online(user.id)
    token = create_access_token(user.id, request.app.state.settings)
    return AuthTokenResponse(
        access_token=token,
        profile=to_profile_out(user, profile, online=True),
    )


@router.get("/api/v1/profiles/personas", response_model=list[ProfileOut])
async def list_personas(
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> list[ProfileOut]:
    rows = (
        await session.execute(
            select(User, Profile)
            .join(Profile, Profile.user_id == User.id)
            .order_by(User.created_at.asc())
        )
    ).all()
    online_map = await redis.online_map([u.id for u, _ in rows])
    return [
        to_profile_out(u, p, online=online_map.get(u.id, False))
        for u, p in rows
    ]


@router.get("/api/v1/profiles/me", response_model=ProfileOut)
async def get_my_profile(
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> ProfileOut:
    user, profile = await fetch_profile_bundle(session, current_user_id)
    await redis.mark_online(current_user_id)
    return to_profile_out(user, profile, online=True)


@router.patch("/api/v1/profiles/me", response_model=ProfileOut)
async def update_my_profile(
    body: ProfileUpdateRequest,
    current_user_id: str = Depends(require_current_user_id),
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
    qdrant: QdrantVibeService = Depends(get_qdrant),
) -> ProfileOut:
    user, profile = await fetch_profile_bundle(session, current_user_id)
    updates = body.model_dump(exclude_unset=True)
    if "vibe_prompts" in updates and updates["vibe_prompts"] is not None:
        updates["vibe_prompts"] = [
            {"question": p["question"], "answer": p["answer"]}
            for p in updates["vibe_prompts"]
        ]
    for field_name, val in updates.items():
        setattr(profile, field_name, val)

    await session.commit()
    await session.refresh(profile)

    await build_and_upsert_user_vibe(session, qdrant, current_user_id)
    await redis.invalidate_prefix("feed:")
    await redis.invalidate_prefix("compat:")
    await redis.mark_online(current_user_id)
    return to_profile_out(user, profile, online=True)


@router.get("/api/v1/profiles/{user_id}", response_model=ProfileOut)
async def get_profile(
    user_id: str,
    session: AsyncSession = Depends(get_db),
    redis: RedisService = Depends(get_redis),
) -> ProfileOut:
    user, profile = await fetch_profile_bundle(session, user_id)
    online = await redis.is_online(user_id)
    return to_profile_out(user, profile, online=online)
