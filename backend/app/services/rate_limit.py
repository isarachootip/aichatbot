"""Per-tenant API and per-end-customer chat rate limiting backed by Redis."""

from dataclasses import dataclass
from time import monotonic
from typing import Protocol, runtime_checkable

from redis.asyncio import Redis

from app.core.logging import get_logger

logger = get_logger("app.services.rate_limit")


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of checking a rate-limit bucket."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


@runtime_checkable
class RateLimiter(Protocol):
    """Fixed-window async rate limiter interface."""

    async def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int = 60,
    ) -> RateLimitDecision: ...


class RedisRateLimiter:
    """Atomic Redis INCR + EXPIRE rate limiter (fails open if Redis is unreachable)."""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client

    async def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int = 60,
    ) -> RateLimitDecision:
        redis_key = f"rl:{key}"
        try:
            count = int(await self._redis.incr(redis_key))
            if count == 1:
                await self._redis.expire(redis_key, window_seconds)
                ttl = window_seconds
            else:
                ttl = max(1, int(await self._redis.ttl(redis_key)))
            allowed = count <= limit
            remaining = max(0, limit - count)
            return RateLimitDecision(
                allowed=allowed,
                limit=limit,
                remaining=remaining,
                retry_after_seconds=0 if allowed else ttl,
            )
        except Exception as exc:
            logger.warning("rate_limit_redis_error_fail_open", key=key, error=str(exc))
            return RateLimitDecision(
                allowed=True, limit=limit, remaining=limit, retry_after_seconds=0
            )


class InMemoryRateLimiter:
    """Deterministic in-memory fixed-window rate limiter for fast unit and API tests."""

    def __init__(self) -> None:
        self._buckets: dict[str, tuple[int, float]] = {}

    async def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int = 60,
    ) -> RateLimitDecision:
        now = monotonic()
        count, expires_at = self._buckets.get(key, (0, 0.0))
        if now >= expires_at:
            count = 0
            expires_at = now + window_seconds
        count += 1
        self._buckets[key] = (count, expires_at)
        allowed = count <= limit
        retry_after = max(1, int(expires_at - now)) if not allowed else 0
        return RateLimitDecision(
            allowed=allowed,
            limit=limit,
            remaining=max(0, limit - count),
            retry_after_seconds=retry_after,
        )
