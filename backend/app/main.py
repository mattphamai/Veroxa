"""Roxa v2 — Dating + Social Hybrid FastAPI Application."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.agents.vibe_graph import VibeMultiAgentEngine
from app.api import (
    ai,
    auth_profiles,
    chat,
    feed,
    matches,
    observability,
    onboarding,
)
from app.api.deps import sync_all_profiles_to_qdrant
from app.core.audit import AuditLog
from app.core.config import Settings
from app.core.db import (
    Base,
    ensure_v3_columns,
    make_async_engine,
    make_async_session_factory,
)
from app.core.logging_config import get_logger, setup_logging
from app.core.otel import setup_opentelemetry
from app.core.redis_service import RedisService
from app.models import entities as _models  # noqa: F401
from app.providers.factory import provider_chain
from app.services.embeddings import Embedder, get_embedder
from app.services.qdrant_service import QdrantVibeService
from app.services.seed import DEMO_VIEWER_ID, ensure_seeded
from app.services.ws_manager import ConnectionManager

log = get_logger(__name__)


class HealthResponse(BaseModel):
    status: str
    service: str
    environment: str
    llm_provider: str
    llm_chain: list[str]
    qdrant_collection: str
    qdrant_mode: str
    redis_live: bool


def create_app(
    settings: Settings | None = None,
    *,
    embedder: Embedder | None = None,
    seed_demo: bool = True,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    setup_logging()

    emb = embedder or get_embedder(cfg)
    engine = make_async_engine(cfg.database_url)
    session_factory = make_async_session_factory(engine)
    redis_svc = RedisService(cfg.redis_url)
    qdrant_svc = QdrantVibeService(cfg, emb)
    ws_manager = ConnectionManager()
    audit_log = AuditLog.from_settings(cfg)
    vibe_engine = VibeMultiAgentEngine(cfg, audit_log=audit_log)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        log.info(
            "Starting %s (env=%s, llm=%s, qdrant=%s)",
            cfg.app_name,
            cfg.environment,
            cfg.llm_provider,
            cfg.qdrant_url,
        )
        await redis_svc.connect()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.run_sync(ensure_v3_columns)
        if seed_demo:
            async with session_factory() as session:
                viewer_id = await ensure_seeded(session)
                application.state.default_demo_user_id = viewer_id
                indexed = await sync_all_profiles_to_qdrant(session, qdrant_svc)
                await redis_svc.mark_online(viewer_id)
                await redis_svc.mark_online("usr_maya")
                await redis_svc.mark_online("usr_elena")
                log.info("Seeded demo data & indexed %d profiles into Qdrant", indexed)
        yield
        await redis_svc.close()
        await engine.dispose()
        log.info("Shutting down %s", cfg.app_name)

    application = FastAPI(
        title=cfg.app_name,
        version="3.0.0",
        description="Roxa 3.0 — Voice-First AI Social & Dating App with Dual-Vector Vibe Matching",
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.embedder = emb
    application.state.engine = engine
    application.state.session_factory = session_factory
    application.state.redis = redis_svc
    application.state.qdrant = qdrant_svc
    application.state.ws_manager = ws_manager
    application.state.audit_log = audit_log
    application.state.vibe_engine = vibe_engine
    application.state.moderate_text_fn = vibe_engine.moderate_text
    application.state.default_demo_user_id = DEMO_VIEWER_ID if seed_demo else None

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def redis_rate_limit_middleware(request: Request, call_next):
        if request.url.path in ("/health", "/api/v1/health"):
            return await call_next(request)
        client_host = request.client.host if request.client else "local"
        allowed, _count = await redis_svc.allow_request(
            client_host, limit_per_min=cfg.rate_limit_per_min
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Try again shortly."},
                headers={"Retry-After": "60"},
            )
        return await call_next(request)

    setup_opentelemetry(application, cfg)

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    @application.get(
        "/api/v1/health", response_model=HealthResponse, tags=["system"]
    )
    async def health() -> HealthResponse:
        chain = [p.name for p in provider_chain(cfg)]
        return HealthResponse(
            status="ok",
            service=cfg.app_name,
            environment=cfg.environment,
            llm_provider=cfg.llm_provider,
            llm_chain=chain,
            qdrant_collection=cfg.qdrant_collection,
            qdrant_mode="memory" if qdrant_svc.is_in_memory else "remote",
            redis_live=redis_svc.is_live_redis,
        )

    application.include_router(auth_profiles.router)
    application.include_router(onboarding.router)
    application.include_router(feed.router)
    application.include_router(matches.router)
    application.include_router(chat.router)
    application.include_router(ai.router)
    application.include_router(observability.router)

    return application


app = create_app()
