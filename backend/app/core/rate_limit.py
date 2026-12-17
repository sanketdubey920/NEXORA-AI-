"""Redis-backed sliding-window rate limiter shared across backend replicas."""

import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from redis import Redis
from redis.exceptions import RedisError

logger = logging.getLogger("career_agent")


@dataclass(frozen=True)
class RateLimitRule:
    category: str
    max_requests: int
    window_seconds: int = 60


AUTH_RULE = RateLimitRule(category="auth", max_requests=30, window_seconds=60)
AI_HEAVY_RULE = RateLimitRule(category="ai_heavy", max_requests=30, window_seconds=60)
DEFAULT_RULE = RateLimitRule(category="default", max_requests=120, window_seconds=60)

# Fallback in-memory buckets used only when fail_open=True and Redis is unavailable
_FALLBACK_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def classify_rate_limit_rule(path: str) -> RateLimitRule:
    """Select rate-limit tier by endpoint category."""
    if "/auth/" in path:
        return AUTH_RULE
    if any(
        seg in path
        for seg in (
            "/analyze",
            "/research",
            "/interview-pack",
            "/mock-interviews",
            "/supporting-docs",
            "/learning-plans",
            "/profile-improvements",
            "/messages",
        )
    ):
        return AI_HEAVY_RULE
    return DEFAULT_RULE


class RedisSlidingWindowRateLimiter:
    """Shared Redis ZSET sliding-window rate limiter with safe failure policy."""

    def __init__(
        self,
        redis_url: str,
        fail_open: bool = True,
        redis_client: Redis | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._fail_open = fail_open
        self._client = redis_client
        self._redis_down_until: float = 0.0

    def _get_client(self) -> Redis:
        if self._client is None:
            self._client = Redis.from_url(
                self._redis_url,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
                decode_responses=True,
            )
        return self._client

    def _check_memory_fallback(self, redis_key: str, rule: RateLimitRule) -> tuple[bool, int]:
        now_s = time.monotonic()
        bucket = _FALLBACK_BUCKETS[redis_key]
        while bucket and now_s - bucket[0] > rule.window_seconds:
            bucket.popleft()
        if len(bucket) >= rule.max_requests:
            return False, len(bucket)
        bucket.append(now_s)
        return True, len(bucket)

    def check_allowed(self, subject_key: str, rule: RateLimitRule) -> tuple[bool, int]:
        """Check and record a request in the sliding window. Returns (allowed, current_count)."""
        redis_key = f"rl:{rule.category}:{subject_key}"
        if self._fail_open and time.monotonic() < self._redis_down_until:
            return self._check_memory_fallback(redis_key, rule)

        now_ms = int(time.time() * 1000)
        window_start_ms = now_ms - (rule.window_seconds * 1000)

        try:
            client = self._get_client()
            pipe = client.pipeline()
            pipe.zremrangebyscore(redis_key, 0, window_start_ms)
            pipe.zadd(redis_key, {f"{now_ms}-{time.monotonic_ns()}": now_ms})
            pipe.zcard(redis_key)
            pipe.expire(redis_key, rule.window_seconds + 5)
            _, _, count, _ = pipe.execute()
            return int(count) <= rule.max_requests, int(count)
        except RedisError as exc:
            logger.warning(
                "Redis rate limiter unavailable (%s); fail_open=%s",
                type(exc).__name__,
                self._fail_open,
            )
            if not self._fail_open:
                raise
            # 15s cooldown circuit breaker avoids repeated 1s socket timeouts when Redis is down
            self._redis_down_until = time.monotonic() + 15.0
            return self._check_memory_fallback(redis_key, rule)
