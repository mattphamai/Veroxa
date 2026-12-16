"""Async Redis service for online presence, JSON caching, and rate-limiting.

Connects to `settings.redis_url` via `redis.asyncio` and transparently degrades
to an in-memory TTL store when Redis is unreachable (local unit tests / CI),
so the API behaves identically in Docker Compose and offline test runs.
"""
from __future__ import annotations

import json
import time
from typing import Any

import redis.asyncio as aioredis

from app.core.logging_config import get_logger

log = get_logger(__name__)


class RedisService:
    def __init__(self, redis_url: str) -> None:
        self.redis_url = redis_url
        self._client: aioredis.Redis | None = None
        self._available: bool | None = None
        self._mem_kv: dict[str, tuple[str, float]] = {}
        self._mem_counters: dict[str, tuple[int, float]] = {}

    async def connect(self) -> bool:
        if not self.redis_url or self.redis_url.startswith("memory://"):
            self._available = False
            return False
        try:
            client = aioredis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
            await client.ping()
            self._client = client
            self._available = True
            log.info("Connected to Redis (%s)", self.redis_url)
            return True
        except Exception as exc:
            log.warning(
                "Redis unavailable (%s) — using in-memory fallback for presence/cache.",
                exc,
            )
            self._client = None
            self._available = False
            return False

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                pass
            self._client = None

    @property
    def is_live_redis(self) -> bool:
        return bool(self._available and self._client is not None)

    def _prune_mem(self) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._mem_kv.items() if exp <= now]
        for k in expired:
            self._mem_kv.pop(k, None)

    # --- JSON Cache ---
    async def get_json(self, key: str) -> Any | None:
        if self.is_live_redis and self._client is not None:
            try:
                raw = await self._client.get(key)
                return json.loads(raw) if raw else None
            except Exception as exc:
                log.warning("Redis GET failed (%s), falling back to memory", exc)
        self._prune_mem()
        entry = self._mem_kv.get(key)
        return json.loads(entry[0]) if entry else None

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        encoded = json.dumps(value)
        if self.is_live_redis and self._client is not None:
            try:
                await self._client.set(key, encoded, ex=max(1, ttl_seconds))
                return
            except Exception as exc:
                log.warning("Redis SET failed (%s), falling back to memory", exc)
        self._prune_mem()
        self._mem_kv[key] = (encoded, time.monotonic() + max(1, ttl_seconds))

    async def invalidate_prefix(self, prefix: str) -> None:
        if self.is_live_redis and self._client is not None:
            try:
                keys = [k async for k in self._client.scan_iter(match=f"{prefix}*")]
                if keys:
                    await self._client.delete(*keys)
            except Exception:
                pass
        for k in [k for k in self._mem_kv if k.startswith(prefix)]:
            self._mem_kv.pop(k, None)

    # --- Real-Time User Presence ---
    async def mark_online(self, user_id: str, ttl_seconds: int = 180) -> None:
        await self.set_json(f"presence:{user_id}", {"online": True}, ttl_seconds)

    async def mark_offline(self, user_id: str) -> None:
        key = f"presence:{user_id}"
        if self.is_live_redis and self._client is not None:
            try:
                await self._client.delete(key)
            except Exception:
                pass
        self._mem_kv.pop(key, None)

    async def is_online(self, user_id: str) -> bool:
        val = await self.get_json(f"presence:{user_id}")
        return bool(val and val.get("online"))

    async def online_map(self, user_ids: list[str]) -> dict[str, bool]:
        out: dict[str, bool] = {}
        for uid in user_ids:
            out[uid] = await self.is_online(uid)
        return out

    # --- Rate Limiting ---
    async def allow_request(
        self, bucket_key: str, limit_per_min: int = 180
    ) -> tuple[bool, int]:
        """Return (allowed, current_count) within a 60-second window."""
        key = f"rl:{bucket_key}"
        if self.is_live_redis and self._client is not None:
            try:
                count = await self._client.incr(key)
                if count == 1:
                    await self._client.expire(key, 60)
                return count <= limit_per_min, int(count)
            except Exception:
                pass
        now = time.monotonic()
        count, exp = self._mem_counters.get(key, (0, 0.0))
        if exp <= now:
            count, exp = 0, now + 60.0
        count += 1
        self._mem_counters[key] = (count, exp)
        return count <= limit_per_min, count
