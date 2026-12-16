import math
import time
from typing import Protocol

from redis.asyncio import Redis

from app.core.config import get_settings


class RateLimiter(Protocol):
    async def check_and_increment(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Increment counter for `key`. Returns `(allowed, retry_after_seconds)`."""
        ...

    async def reset(self, key: str) -> None:
        """Reset rate-limit counter for `key` (e.g. after successful login)."""
        ...


class InMemoryRateLimiter:
    """Thread/async-safe fixed-window in-memory rate limiter for tests and local dev."""

    def __init__(self) -> None:
        self._buckets: dict[str, tuple[int, float]] = {}

    async def check_and_increment(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        now = time.monotonic()
        count, reset_at = self._buckets.get(key, (0, 0.0))
        if now >= reset_at:
            self._buckets[key] = (1, now + window_seconds)
            return True, 0

        new_count = count + 1
        self._buckets[key] = (new_count, reset_at)
        if new_count > limit:
            retry_after = max(1, math.ceil(reset_at - now))
            return False, retry_after
        return True, 0

    async def reset(self, key: str) -> None:
        self._buckets.pop(key, None)


class RedisRateLimiter:
    """Redis-backed fixed-window rate limiter for multi-worker deployments."""

    def __init__(self, redis_url: str) -> None:
        self._redis: Redis = Redis.from_url(redis_url, decode_responses=True)

    async def check_and_increment(
        self,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        redis_key = f"rl:{key}"
        count = int(await self._redis.incr(redis_key))
        if count == 1:
            await self._redis.expire(redis_key, window_seconds)
        if count > limit:
            ttl = int(await self._redis.ttl(redis_key))
            return False, max(1, ttl if ttl > 0 else window_seconds)
        return True, 0

    async def reset(self, key: str) -> None:
        await self._redis.delete(f"rl:{key}")

    async def close(self) -> None:
        await self._redis.aclose()


_limiter_instance: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    global _limiter_instance
    if _limiter_instance is None:
        settings = get_settings()
        if settings.app_env == "test":
            _limiter_instance = InMemoryRateLimiter()
        else:
            _limiter_instance = RedisRateLimiter(settings.redis_url)
    return _limiter_instance
