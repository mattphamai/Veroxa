"""Environment-driven configuration for Roxa 3.0 (Voice-First AI Social & Dating)."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass
class Settings:
    # App & CORS
    app_name: str = "Roxa API"
    environment: str = "development"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Data Stores (PostgreSQL, Redis, Qdrant)
    database_url: str = "postgresql+psycopg://roxa:roxa@localhost:5432/roxa"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "roxa_vibes"

    # Embeddings & Cross-Encoder Reranking (Hugging Face local models)
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384
    use_fake_embeddings: bool = False
    rerank_enabled: bool = True
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Swappable LLM Providers & Task-Based Hybrid Routing
    # Default / Creative reasoning tier -> Local Apple Silicon MLX Qwen4 Unbound first!
    llm_provider: str = "mlx"
    llm_fallbacks: str = "openai,anthropic,fake"
    # Lightweight / Fast tier (inherits llm_provider when empty, or set e.g. 'mlx' / 'ollama')
    lightweight_provider: str = ""
    lightweight_ollama_model: str = "llama3.1:8b"
    lightweight_fallbacks: str = "openai,anthropic,fake"

    # Apple Silicon MLX Server (mlx_lm.server / oMLX OpenAI-compatible endpoint)
    mlx_base_url: str = "http://localhost:8080/v1"
    mlx_model: str = "nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit"
    mlx_fallback_model: str = "mlx-community/Qwen4-35B-A3B-8bit"
    mlx_api_key: str = "mlx-local"
    mlx_timeout_seconds: float = 120.0

    # Local-First Voice Privacy & Optional Local STT/TTS Endpoints
    voice_local_only: bool = True
    stt_local_url: str = ""
    tts_local_url: str = ""

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    # Auth, Security & Rate Limiting
    jwt_secret: str = "roxa-dev-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 10080  # 7 days
    api_key: str = ""
    rate_limit_per_min: int = 180

    # Caching
    cache_enabled: bool = True
    cache_ttl_seconds: int = 300
    cache_max_entries: int = 512
    semantic_cache_threshold: float = 0.95

    # OpenTelemetry & Tracing
    trace_enabled: bool = True
    trace_max_entries: int = 200
    otel_service_name: str = "roxa-backend"
    otel_exporter_otlp_endpoint: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    # Router Circuit Breaker
    router_cooldown_seconds: int = 30
    router_max_cooldown_seconds: int = 300
    router_token_budget: int = 0

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["*"]

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_name=_env("APP_NAME", "Roxa API"),
            environment=_env("ENVIRONMENT", "development"),
            cors_origins=_env(
                "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
            ),
            database_url=_env(
                "DATABASE_URL",
                "postgresql+psycopg://roxa:roxa@localhost:5432/roxa",
            ),
            redis_url=_env("REDIS_URL", "redis://localhost:6379/0"),
            qdrant_url=_env("QDRANT_URL", "http://localhost:6333"),
            qdrant_collection=_env("QDRANT_COLLECTION", "roxa_vibes"),
            embedding_model=_env(
                "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
            ),
            embedding_dim=_env_int("EMBEDDING_DIM", 384),
            use_fake_embeddings=_env_bool("USE_FAKE_EMBEDDINGS", False),
            rerank_enabled=_env_bool("RERANK_ENABLED", True),
            rerank_model=_env(
                "RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"
            ),
            llm_provider=_env("LLM_PROVIDER", "mlx").lower(),
            llm_fallbacks=_env("LLM_FALLBACKS", "openai,anthropic,fake"),
            lightweight_provider=_env("LIGHTWEIGHT_PROVIDER", "").lower(),
            lightweight_ollama_model=_env(
                "LIGHTWEIGHT_OLLAMA_MODEL", "llama3.1:8b"
            ),
            lightweight_fallbacks=_env(
                "LIGHTWEIGHT_FALLBACKS", "openai,anthropic,fake"
            ),
            mlx_base_url=_env("MLX_BASE_URL", "http://localhost:8080/v1"),
            mlx_model=_env(
                "MLX_MODEL", "nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit"
            ),
            mlx_fallback_model=_env(
                "MLX_FALLBACK_MODEL", "mlx-community/Qwen4-35B-A3B-8bit"
            ),
            mlx_api_key=_env("MLX_API_KEY", "mlx-local"),
            mlx_timeout_seconds=_env_float("MLX_TIMEOUT_SECONDS", 120.0),
            voice_local_only=_env_bool("VOICE_LOCAL_ONLY", True),
            stt_local_url=_env("STT_LOCAL_URL"),
            tts_local_url=_env("TTS_LOCAL_URL"),
            openai_api_key=_env("OPENAI_API_KEY"),
            openai_model=_env("OPENAI_MODEL", "gpt-4o-mini"),
            openai_base_url=_env("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            anthropic_api_key=_env("ANTHROPIC_API_KEY"),
            anthropic_model=_env("ANTHROPIC_MODEL", "claude-sonnet-4-5"),
            ollama_host=_env("OLLAMA_HOST", "http://localhost:11434"),
            ollama_model=_env("OLLAMA_MODEL", "llama3.1:8b"),
            jwt_secret=_env(
                "JWT_SECRET", "roxa-dev-secret-change-in-production"
            ),
            jwt_algorithm=_env("JWT_ALGORITHM", "HS256"),
            jwt_expire_minutes=_env_int("JWT_EXPIRE_MINUTES", 10080),
            api_key=_env("ROXA_API_KEY"),
            rate_limit_per_min=_env_int("RATE_LIMIT_PER_MIN", 180),
            cache_enabled=_env_bool("CACHE_ENABLED", True),
            cache_ttl_seconds=_env_int("CACHE_TTL_SECONDS", 300),
            cache_max_entries=_env_int("CACHE_MAX_ENTRIES", 512),
            semantic_cache_threshold=_env_float(
                "SEMANTIC_CACHE_THRESHOLD", 0.95
            ),
            trace_enabled=_env_bool("TRACE_ENABLED", True),
            trace_max_entries=_env_int("TRACE_MAX_ENTRIES", 200),
            otel_service_name=_env("OTEL_SERVICE_NAME", "roxa-backend"),
            otel_exporter_otlp_endpoint=_env("OTEL_EXPORTER_OTLP_ENDPOINT"),
            langfuse_public_key=_env("LANGFUSE_PUBLIC_KEY"),
            langfuse_secret_key=_env("LANGFUSE_SECRET_KEY"),
            langfuse_host=_env("LANGFUSE_HOST", "https://cloud.langfuse.com"),
            router_cooldown_seconds=_env_int("ROUTER_COOLDOWN_SECONDS", 30),
            router_max_cooldown_seconds=_env_int(
                "ROUTER_MAX_COOLDOWN_SECONDS", 300
            ),
            router_token_budget=_env_int("ROUTER_TOKEN_BUDGET", 0),
        )
