"""Checkpoint 2 comprehensive tests: Auth, Dual-Mode Vibe Feed, Hangouts,
Redis caching, Qdrant + BM25 discovery, WebSocket live chat, Voice WAV synthesis,
SHA-256 Safety Audit ledger, and OpenTelemetry tracing.
"""
from __future__ import annotations

import base64
import os

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.voice_vibe import inspect_wav


@pytest.fixture()
def client(tmp_path):
    audit_file = tmp_path / "safety_audit.jsonl"
    os.environ["ROXA_AUDIT_LOG"] = str(audit_file)
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'roxa_test.db'}",
        redis_url="memory://",
        qdrant_url=":memory:",
        use_fake_embeddings=True,
        llm_provider="fake",
        llm_fallbacks="fake",
        rate_limit_per_min=500,
    )
    app = create_app(settings, seed_demo=True)
    with TestClient(app) as tc:
        yield tc
    os.environ.pop("ROXA_AUDIT_LOG", None)


def test_register_login_and_profile_update(client: TestClient) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "nia@roxa.app",
            "handle": "nia.sol",
            "password": "super-secret-password",
            "display_name": "Nia Sol",
            "age": 25,
            "city": "San Francisco",
            "neighborhood": "Hayes Valley",
            "bio": "Ambient synth sets, ceramics, and late-night KBBQ.",
            "vibe_tags": ["Vinyl House", "Ceramics", "Late-Night KBBQ"],
            "current_mode": "both",
        },
    )
    assert reg.status_code == 201, reg.text
    token = reg.json()["access_token"]
    assert reg.json()["profile"]["handle"] == "@nia.sol"

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "nia@roxa.app", "password": "super-secret-password"},
    )
    assert login.status_code == 200
    assert login.json()["profile"]["display_name"] == "Nia Sol"

    upd = client.patch(
        "/api/v1/profiles/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"status_text": "Down for vinyl bars tonight", "current_mode": "dating"},
    )
    assert upd.status_code == 200
    assert upd.json()["status_text"] == "Down for vinyl bars tonight"
    assert upd.json()["current_mode"] == "dating"


def test_dual_mode_feed_hangouts_redis_cache_and_voice_wav(client: TestClient) -> None:
    # First request -> cache MISS
    r1 = client.get("/api/v1/feed?mode=dating")
    assert r1.status_code == 200
    assert r1.headers.get("X-Cache") == "MISS"
    dating_posts = r1.json()
    assert len(dating_posts) >= 4
    assert all(p["mode"] in ("dating", "both") for p in dating_posts)

    # Repeat request -> cache HIT
    r2 = client.get("/api/v1/feed?mode=dating")
    assert r2.status_code == 200
    assert r2.headers.get("X-Cache") == "HIT"

    # Social mode filters out dating-only posts
    rs = client.get("/api/v1/feed?mode=social")
    assert rs.status_code == 200
    assert all(p["mode"] in ("social", "both") for p in rs.json())

    # Join & unjoin a Live Local Hangout (Skate Sunday)
    join_resp = client.post(
        "/api/v1/feed/posts/post_sora_skate/join",
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert join_resp.status_code == 200
    assert join_resp.json()["viewer_joined"] is True

    # React to a post
    react_resp = client.post(
        "/api/v1/feed/posts/post_kbbq_hang/react",
        json={"emoji": "🥂"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert react_resp.status_code == 200
    assert "🥂" in react_resp.json()["viewer_reactions"]

    # Voice Vibe preview synthesizes valid RIFF/WAV audio + waveform bars
    voice_resp = client.get("/api/v1/feed/posts/post_elena_cinema/voice-preview")
    assert voice_resp.status_code == 200
    vbody = voice_resp.json()
    wav_bytes = base64.b64decode(vbody["audio_wav_base64"])
    meta = inspect_wav(wav_bytes)
    assert meta["sample_rate_hz"] == 16000
    assert meta["duration_ms"] >= 240
    assert len(vbody["waveform"]) == 28


def test_qdrant_bm25_hybrid_discovery_and_spark(client: TestClient) -> None:
    disc = client.get(
        "/api/v1/discover?mode=dating&q=vinyl+ceramics+KBBQ+Contax",
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert disc.status_code == 200
    candidates = disc.json()
    assert len(candidates) >= 3
    # Maya Chen has Vinyl House, Late-Night KBBQ, Ceramics, Contax T2 -> top match!
    assert candidates[0]["profile"]["user_id"] == "usr_maya"
    assert candidates[0]["vibe_score"] >= 70

    # Spark Sora Takahashi
    spark = client.post(
        "/api/v1/matches/spark",
        json={"target_user_id": "usr_sora", "mode": "dating", "action": "spark"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert spark.status_code == 200
    assert spark.json()["status"] == "matched"
    assert spark.json()["partner"]["user_id"] == "usr_sora"


def test_websocket_live_chat_typing_recap_and_safety_audit(client: TestClient) -> None:
    with (
        client.websocket_connect("/ws/chat/mtch_alex_maya?user_id=usr_alex") as ws_alex,
        client.websocket_connect("/ws/chat/mtch_alex_maya?user_id=usr_maya") as ws_maya,
    ):
        # Drain initial presence broadcasts
        p1 = ws_alex.receive_json()
        assert p1["type"] == "presence"
        _ = ws_alex.receive_json()  # maya joined
        _ = ws_maya.receive_json()  # maya own presence

        # Typing indicator from Alex -> Maya receives it
        ws_alex.send_json({"type": "typing", "is_typing": True})
        typing_evt = ws_maya.receive_json()
        assert typing_evt["type"] == "typing"
        assert typing_evt["user_id"] == "usr_alex"
        assert typing_evt["is_typing"] is True

        # Live chat message from Alex -> broadcast to both participants
        ws_alex.send_json(
            {
                "type": "message",
                "content": "Bringing my Masayoshi Takanaka LP too — see you at 9:15!",
            }
        )
        evt_maya = ws_maya.receive_json()
        evt_alex = ws_alex.receive_json()
        assert evt_maya["type"] == "message"
        assert "Masayoshi Takanaka" in evt_maya["message"]["content"]
        assert evt_alex["message"]["id"] == evt_maya["message"]["id"]

    # Blocked scam message via REST logs to SHA-256 hash-chained safety audit ledger
    blocked = client.post(
        "/api/v1/chat/mtch_alex_maya/messages",
        json={"content": "Hey send crypto via wire transfer right now"},
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert blocked.status_code == 422

    audit_verify = client.get("/api/v1/safety/audit/verify")
    assert audit_verify.status_code == 200
    assert audit_verify.json()["valid"] is True
    assert audit_verify.json()["entries"] >= 1

    # Thread Recap endpoint
    recap = client.post(
        "/api/v1/chat/mtch_alex_maya/recap",
        headers={"X-Demo-User-Id": "usr_alex"},
    )
    assert recap.status_code == 200
    assert recap.json()["message_count"] >= 3
    assert len(recap.json()["summary"]) > 20

    # OpenTelemetry & X-Trace-Id header verification
    assert "X-Trace-Id" in recap.headers
    obs = client.get("/api/v1/observability/traces")
    assert obs.status_code == 200
    assert obs.json()["otel_exported_spans"] > 0
    assert len(obs.json()["traces"]) > 0
