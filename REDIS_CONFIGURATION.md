# Redis Configuration — Shared Rate Limiting

Redis is used by `RedisSlidingWindowRateLimiter` (`backend/app/core/rate_limit.py`) to enforce consistent sliding-window rate limits across all FastAPI / Uvicorn backend replicas.

---

## 1. Environment Variables

```env
REDIS_URL=redis://localhost:6379/0
RATE_LIMIT_FAIL_OPEN=true
```

- **Production Recommendation:**
  - Use TLS (`rediss://...`) and strong authentication (`rediss://:<password>@<host>:<port>/0`) when connecting to managed Redis (AWS ElastiCache, Upstash, Redis Cloud, etc.).
  - Set `RATE_LIMIT_FAIL_OPEN=false` if strict security enforcement is required even during Redis outages (requests will fail closed rather than bypassing rate limits). Keep `true` only if availability takes precedence over rate-limit enforcement during transient Redis restarts.

---

## 2. Endpoint Rate-Limit Categories

Defined in `backend/app/core/rate_limit.py` via `classify_rate_limit_rule(path)`:

| Category | Matched Paths | Limit | Window |
| :--- | :--- | :--- | :--- |
| `auth` (`AUTH_RULE`) | `/api/v1/auth/*` | 30 requests | 60 seconds |
| `ai_heavy` (`AI_HEAVY_RULE`) | `/messages`, `/tailor`, `/research`, `/turns`, `/evaluate`, `/skill-roadmap` | 30 requests | 60 seconds |
| `default` (`DEFAULT_RULE`) | All other `/api/v1/*` endpoints | 120 requests | 60 seconds |

### Subject Keying
- Authenticated user requests are keyed by `user:<user_id>` when `access_token` is present and valid.
- Unauthenticated requests fall back to client IP (`ip:<client_ip>`), honoring the first IP in `X-Forwarded-For` when behind a trusted reverse proxy.

---

## 3. Algorithm & Key Lifecycle

Each check executes an atomic Redis pipeline on key `ratelimit:<category>:<subject_key>`:
1. `ZREMRANGEBYSCORE` removes timestamps older than `now - window_seconds`.
2. `ZCARD` counts active requests in the current window.
3. `ZADD` records `<now>:<uuid4>` with score `now`.
4. `EXPIRE` sets TTL to `window_seconds + 5` so idle keys are automatically evicted by Redis without manual cleanup.

---

## 4. Local Docker Service (`docker-compose.yml`)

```yaml
redis:
  image: redis:7-alpine
  container_name: career_agent_redis
  ports:
    - "6379:6379"
  volumes:
    - redis_data:/data
  healthcheck:
    test: ["CMD", "redis-cli", "ping"]
    interval: 10s
    timeout: 5s
    retries: 5
```

---

## 5. Verification

Shared multi-instance limiting was verified in `backend/tests/test_infrastructure_hardening.py::test_live_redis_shared_rate_limit_across_instances` against live Redis 7 (`localhost:6379`), confirming that two independent `RedisSlidingWindowRateLimiter` instances share the same request counter and block the 5th request when `max_requests=4`. Fail-closed behavior (`fail_open=False`) was verified in `test_redis_fail_closed_policy_raises_when_unreachable`.
