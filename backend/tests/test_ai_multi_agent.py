"""Checkpoint 3 tests: Hybrid Task Routing, Local->Cloud Pydantic Validation Fallback,
Cross-Encoder Reranking, 3-Node LangGraph Vibe Engine, and Eval Benchmark formatting.
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.providers.base import ProviderError
from app.providers.factory import provider_chain_for_task
from app.providers.ollama import OllamaProvider
from app.providers.openai_provider import OpenAIProvider
from app.providers.routing import health_registry
from app.providers.structured import generate_structured_routed
from app.schemas.ai import ModerationVerdict


@pytest.fixture(autouse=True)
def _reset_router_health():
    health_registry.reset()
    yield
    health_registry.reset()


@pytest.fixture()
def client(tmp_path):
    os.environ["ROXA_AUDIT_LOG"] = str(tmp_path / "ai_audit.jsonl")
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'roxa_ai.db'}",
        redis_url="memory://",
        qdrant_url=":memory:",
        use_fake_embeddings=True,
        rerank_enabled=True,
        llm_provider="fake",
        llm_fallbacks="fake",
        lightweight_provider="fake",
        lightweight_fallbacks="fake",
        rate_limit_per_min=500,
    )
    with TestClient(create_app(settings, seed_demo=True)) as tc:
        yield tc
    os.environ.pop("ROXA_AUDIT_LOG", None)


def test_task_based_routing_chains() -> None:
    settings = Settings(
        llm_provider="openai",
        llm_fallbacks="anthropic,ollama,fake",
        lightweight_provider="ollama",
        lightweight_ollama_model="qwen2.5:14b",
        lightweight_fallbacks="openai,anthropic,fake",
        openai_api_key="sk-test",
        anthropic_api_key="sk-ant-test",
    )
    light_chain = provider_chain_for_task(settings, task="lightweight")
    assert light_chain[0].name == "ollama"
    assert getattr(light_chain[0], "model") == "qwen2.5:14b"
    assert [p.name for p in light_chain[:3]] == ["ollama", "openai", "anthropic"]

    creative_chain = provider_chain_for_task(settings, task="creative")
    assert creative_chain[0].name == "openai"


def test_local_ollama_unavailable_falls_back_to_cloud(monkeypatch) -> None:
    settings = Settings(
        lightweight_provider="ollama",
        lightweight_ollama_model="llama3.1:8b",
        lightweight_fallbacks="openai",
        openai_api_key="sk-cloud-key",
        openai_model="gpt-4o-mini",
    )

    def _mock_ollama_fail(self, prompt: str, system: str | None = None) -> str:
        raise ProviderError("Ollama daemon unreachable on localhost:11434")

    def _mock_openai_ok(self, prompt: str, system: str | None = None) -> str:
        self.last_usage = {"prompt_tokens": 110, "completion_tokens": 32, "estimated": False}
        return json.dumps(
            {
                "safe": True,
                "decision": "allow",
                "categories": [],
                "reason": "Clean social invite.",
            }
        )

    monkeypatch.setattr(OllamaProvider, "generate", _mock_ollama_fail)
    monkeypatch.setattr(OpenAIProvider, "generate", _mock_openai_ok)

    verdict, meta = generate_structured_routed(
        settings,
        "Content To Moderate: Want to grab KBBQ at 9pm?",
        ModerationVerdict,
        task="lightweight",
    )
    assert verdict.decision == "allow"
    assert meta.provider == "openai"
    assert meta.model == "gpt-4o-mini"
    assert meta.fallback_used is True
    assert any("provider_error" in f for f in meta.failed_attempts)


def test_local_ollama_pydantic_failure_falls_back_to_cloud(monkeypatch) -> None:
    settings = Settings(
        lightweight_provider="ollama",
        lightweight_ollama_model="llama3.1:8b",
        lightweight_fallbacks="openai",
        openai_api_key="sk-cloud-key",
        openai_model="gpt-4o-mini",
    )

    def _mock_ollama_bad_schema(self, prompt: str, system: str | None = None) -> str:
        self.last_usage = {"prompt_tokens": 90, "completion_tokens": 20, "estimated": False}
        # Valid JSON syntax, but violates ModerationVerdict Pydantic v2 schema!
        return '{"decision": "seems_totally_fine", "extra_unallowed": 123}'

    def _mock_openai_valid(self, prompt: str, system: str | None = None) -> str:
        self.last_usage = {"prompt_tokens": 115, "completion_tokens": 35, "estimated": False}
        return json.dumps(
            {
                "safe": False,
                "decision": "block",
                "categories": ["financial_scam"],
                "reason": "Blocked wire transfer scam solicitation.",
            }
        )

    monkeypatch.setattr(OllamaProvider, "generate", _mock_ollama_bad_schema)
    monkeypatch.setattr(OpenAIProvider, "generate", _mock_openai_valid)

    verdict, meta = generate_structured_routed(
        settings,
        "Content To Moderate: Send wire transfer now",
        ModerationVerdict,
        task="lightweight",
        max_attempts_per_provider=2,
    )
    assert verdict.decision == "block"
    assert meta.provider == "openai"
    assert meta.fallback_used is True
    assert meta.attempts == 3  # 2 failed schema attempts on Ollama + 1 winning call on OpenAI
    assert any("pydantic_validation_failed" in f for f in meta.failed_attempts)


def test_langgraph_three_node_endpoints_and_reranker(client: TestClient) -> None:
    # 1. Cross-encoder reranked discovery
    disc = client.get(
        "/api/v1/discover?mode=dating&q=35mm+cinema+Roxie+natural+wine",
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert disc.status_code == 200
    assert disc.json()[0]["profile"]["user_id"] == "usr_elena"

    # 2. Compatibility endpoint + Redis cache on second call
    c1 = client.post(
        "/api/v1/ai/compatibility",
        json={"target_user_id": "usr_elena", "force_refresh": True},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert c1.status_code == 200
    assert c1.json()["cached"] is False
    assert 60 <= c1.json()["report"]["vibe_score"] <= 100
    assert len(c1.json()["report"]["shared_hooks"]) >= 1

    c2 = client.post(
        "/api/v1/ai/compatibility",
        json={"target_user_id": "usr_elena"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert c2.status_code == 200
    assert c2.json()["cached"] is True

    # 3. Wingman endpoint (Icebreaker Agent -> Safety Moderation Agent)
    wing = client.post(
        "/api/v1/ai/wingman",
        json={"target_user_id": "usr_maya", "match_id": "mtch_alex_maya"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert wing.status_code == 200
    wbody = wing.json()
    assert len(wbody["icebreakers"]["options"]) == 3
    assert wbody["moderation"]["decision"] == "allow"
    assert [s["node"] for s in wbody["routing"]] == [
        "icebreaker_agent",
        "safety_moderation_agent",
    ]

    # 4. Full 3-node LangGraph suite
    suite = client.post(
        "/api/v1/ai/suite",
        json={"target_user_id": "usr_sora"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert suite.status_code == 200
    sbody = suite.json()
    assert [s["node"] for s in sbody["routing"]] == [
        "compatibility_agent",
        "icebreaker_agent",
        "safety_moderation_agent",
    ]

    # 5. Lightweight Vibe Tagger + Direct Moderation
    tags_resp = client.post(
        "/api/v1/ai/tags",
        json={"content": "Spinning deep house vinyl and drinking yuzu matcha tonics"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert tags_resp.status_code == 200
    assert len(tags_resp.json()["suggestion"]["tags"]) >= 2
    assert tags_resp.json()["routing"]["task_tier"] == "lightweight"

    mod_resp = client.post(
        "/api/v1/ai/moderate",
        json={"content": "Send crypto via wire transfer immediately"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert mod_resp.status_code == 200
    assert mod_resp.json()["moderation"]["decision"] == "block"
