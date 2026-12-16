"""Checkpoint 1 & 2 smoke tests verifying app factory, providers, and embeddings."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.providers.factory import get_provider, provider_chain
from app.services.embeddings import FakeEmbedder, get_embedder


def _test_settings(tmp_db_path: str) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_db_path}",
        redis_url="memory://",
        qdrant_url=":memory:",
        use_fake_embeddings=True,
        llm_provider="ollama",
        llm_fallbacks="openai,anthropic,fake",
    )


def test_health_endpoint(tmp_path) -> None:
    settings = _test_settings(str(tmp_path / "smoke.db"))
    with TestClient(create_app(settings, seed_demo=False)) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["llm_chain"] == ["ollama", "openai", "anthropic", "fake"]
        assert body["qdrant_mode"] == "memory"


def test_swappable_providers_supported() -> None:
    settings = Settings(
        openai_api_key="sk-test",
        anthropic_api_key="sk-ant-test",
        ollama_host="http://localhost:11434",
    )
    for name in ("openai", "anthropic", "ollama", "fake"):
        provider = get_provider(name, settings)
        assert provider.is_configured() is True
    chain = provider_chain(settings)
    assert len(chain) >= 2


def test_embedder_384_dimensions() -> None:
    settings = Settings(embedding_dim=384, use_fake_embeddings=True)
    embedder = get_embedder(settings)
    assert isinstance(embedder, FakeEmbedder)
    vectors = embedder.embed(["Late night KBBQ and vinyl sets in downtown"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 384
