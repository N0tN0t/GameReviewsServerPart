import json
import random
import time
from typing import Any
from uuid import UUID, uuid4

import redis.asyncio as aioredis


class RedisGameCache:
    def __init__(self, client: aioredis.Redis, base_ttl: int = 300) -> None:
        self._redis = client
        self._base_ttl = base_ttl

    @staticmethod
    def _card_key(game_id: UUID) -> str:
        return f"game:card:{game_id}"

    @staticmethod
    def _reviews_key(game_id: UUID) -> str:
        return f"game:reviews:p1:{game_id}"

    async def get_game_card(self, game_id: UUID) -> dict[str, Any] | None:
        raw = await self._redis.get(self._card_key(game_id))
        return json.loads(raw) if raw else None

    async def set_game_card(self, game_id: UUID, payload: dict[str, Any]) -> None:
        jitter = random.randint(0, int(self._base_ttl * 0.2))
        await self._redis.setex(
            self._card_key(game_id),
            self._base_ttl + jitter,
            json.dumps(payload, ensure_ascii=False),
        )

    async def get_reviews_first_page(self, game_id: UUID) -> list[dict[str, Any]] | None:
        raw = await self._redis.get(self._reviews_key(game_id))
        return json.loads(raw) if raw else None

    async def set_reviews_first_page(self, game_id: UUID, payload: list[dict[str, Any]]) -> None:
        jitter = random.randint(0, int(self._base_ttl * 0.2))
        await self._redis.setex(
            self._reviews_key(game_id),
            self._base_ttl + jitter,
            json.dumps(payload, ensure_ascii=False),
        )

    async def acquire_stampede_lock(self, game_id: UUID) -> bool:
        return bool(await self._redis.set(f"lock:game:{game_id}", "1", ex=5, nx=True))

    async def invalidate_game(self, game_id: UUID) -> None:
        await self._redis.delete(self._card_key(game_id), self._reviews_key(game_id))

    async def invalidate_reviews(self, game_id: UUID) -> None:
        await self._redis.delete(self._reviews_key(game_id))


class RedisRateLimiter:
    """Реализация ограничителя частоты запросов по алгоритму скользящего окна (ZSET)."""

    def __init__(self, client: aioredis.Redis) -> None:
        self._redis = client

    async def is_allowed(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now_ms = int(time.time() * 1000)
        window_start_ms = now_ms - window_seconds * 1000
        member = f"{now_ms}:{uuid4().hex}"

        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, window_start_ms)
            pipe.zadd(key, {member: now_ms})
            pipe.zcard(key)
            pipe.expire(key, window_seconds)
            results = await pipe.execute()

        current_count = int(results[2])
        return current_count <= max_requests
