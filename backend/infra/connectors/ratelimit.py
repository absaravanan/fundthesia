"""Token-bucket rate limits shared by all workers (Redis), with an in-process fallback."""

from __future__ import annotations

import asyncio
import logging
import time

logger = logging.getLogger(__name__)

# Atomic token bucket: KEYS[1]=bucket, ARGV = rate/sec, capacity, now, cost.
# Returns seconds to wait (0 = acquired).
_LUA = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])
local b = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(b[1]) or cap
local ts = tonumber(b[2]) or now
tokens = math.min(cap, tokens + (now - ts) * rate)
local wait = 0
if tokens >= cost then
  tokens = tokens - cost
else
  wait = (cost - tokens) / rate
end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil(cap / rate) + 60)
return tostring(wait)
"""


class _LocalBucket:
    def __init__(self, rate: float, capacity: float):
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.ts = time.monotonic()
        self.lock = asyncio.Lock()

    async def acquire(self, cost: float = 1.0) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.ts) * self.rate)
                self.ts = now
                if self.tokens >= cost:
                    self.tokens -= cost
                    return
                await asyncio.sleep((cost - self.tokens) / self.rate)


class RateLimiter:
    def __init__(self, redis_url: str | None = None):
        self._redis_url = redis_url
        self._redis = None
        self._redis_failed = False
        self._local: dict[str, _LocalBucket] = {}

    async def _client(self):
        if self._redis_failed or not self._redis_url:
            return None
        if self._redis is None:
            try:
                import redis.asyncio as aioredis

                client = aioredis.from_url(self._redis_url, socket_connect_timeout=1)
                await client.ping()
                self._redis = client
            except Exception as exc:  # pragma: no cover - depends on infra
                logger.info("Rate limiter falling back to in-process buckets: %s", exc)
                self._redis_failed = True
                return None
        return self._redis

    async def acquire(self, key: str, rate: float, capacity: float | None = None, cost: float = 1.0) -> None:
        if rate <= 0:
            return
        capacity = capacity or max(1.0, rate)
        client = await self._client()
        if client is not None:
            try:
                while True:
                    wait = float(
                        await client.eval(_LUA, 1, f"ratelimit:{key}", rate, capacity, time.time(), cost)
                    )
                    if wait <= 0:
                        return
                    await asyncio.sleep(min(wait, 60))
                    # The bucket already reserved nothing; try again.
            except Exception as exc:  # pragma: no cover - depends on infra
                logger.warning("Redis rate limit failed (%s); using local bucket", exc)
                self._redis_failed = True
        bucket = self._local.get(key)
        if bucket is None:
            bucket = self._local[key] = _LocalBucket(rate, capacity)
        await bucket.acquire(cost)


_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        try:
            from settings import REDIS_URL
        except Exception:  # pragma: no cover
            REDIS_URL = None
        _limiter = RateLimiter(REDIS_URL)
    return _limiter
