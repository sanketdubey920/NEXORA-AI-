# Infrastructure Hardening Report — Meridian Career AI

**Date:** 2026-12-10  
**Scope:** Multi-replica production readiness hardening for the AI Career Agent backend and frontend.

---

## 1. Executive Summary

All five multi-replica deployment blockers identified in the independent production audit have been resolved and verified against live PostgreSQL 16 + `pgvector`, live Redis 7, live SeaweedFS S3-compatible object storage, and Chromium Playwright E2E tests:

| Blocker | Previous State | Hardened Implementation | Verification Status |
| :--- | :--- | :--- | :--- |
| **1. Rate Limiting** | Process-local in-memory dict | Redis ZSET sliding-window (`RedisSlidingWindowRateLimiter` in `backend/app/core/rate_limit.py`) | Verified with 2 simulated worker instances against live Redis (`localhost:6379`) + fail-closed test |
| **2. LangGraph Checkpointing** | In-memory `MemorySaver` | PostgreSQL-backed `PostgresSaver` (`get_langgraph_checkpointer` in `backend/app/ai/checkpointer.py`) with `MemorySaver` fallback for SQLite unit tests | Verified HITL interrupt/resume persistence across simulated process restarts against live PostgreSQL 16 (`localhost:5433`) |
| **3. Object Storage** | Local `.private_storage/` directory only | Private S3 / Cloudflare R2 / SeaweedFS abstraction (`ObjectStorageService` in `backend/app/services/storage_service.py`) + `GET /api/v1/resumes/{version_id}/download-url` | Verified mocked boto3 + live SeaweedFS S3 (`localhost:9000`) `put_object`, `get_object`, and presigned URL `httpx.get` |
| **4. Global CSRF Protection** | Per-route `require_csrf` on selected routes | Global middleware (`security_rate_limit_and_csrf` in `backend/app/main.py`) enforcing `X-CSRF-Token` on all cookie-authenticated `POST`, `PUT`, `PATCH`, `DELETE` under `/api/v1/` (exempting `/auth/login`, `/auth/register`, `/auth/logout`) + frontend header forwarding | Verified positive/negative `POST`, `PATCH`, and SSE requests in `pytest` and Chromium Playwright E2E |
| **5. Gemini Production Config** | Basic `ChatGoogleGenerativeAI` instantiation | Configurable `llm_max_retries` (`2`), `llm_timeout_seconds` (`45.0`), explicit model names without silent substitution, and `safe_provider_exception_handler` mapping `429` / timeout / `500` safely without leaking secrets | Verified in `backend/app/ai/providers.py`, `backend/app/main.py`, and `test_core.py` |

---

## 2. Detailed Changes by Component

### 2.1 Redis-Backed Sliding-Window Rate Limiting
- **Files:** `backend/app/core/rate_limit.py`, `backend/app/main.py`, `backend/app/core/config.py`, `backend/requirements.txt` (`redis>=5.2.0`)
- **Behavior:**
  - `classify_rate_limit_rule(path)` assigns endpoint categories:
    - `auth` (`/api/v1/auth/*`): `30` requests / `60s` (`AUTH_RULE`)
    - `ai_heavy` (chat messages, tailoring, company research, interview turns/evaluations, skill roadmap): `30` requests / `60s` (`AI_HEAVY_RULE`)
    - `default`: `120` requests / `60s` (`DEFAULT_RULE`)
  - Uses atomic Redis ZSET pipeline (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `EXPIRE`).
  - Failure policy is controlled by `RATE_LIMIT_FAIL_OPEN` (`fail_open: bool = True` default for local convenience; set `RATE_LIMIT_FAIL_OPEN=false` in strict production to fail closed with `RuntimeError` / `503` if Redis is unreachable).

### 2.2 Persistent PostgreSQL LangGraph Checkpointing
- **Files:** `backend/app/ai/checkpointer.py`, `backend/app/services/application_workflow_service.py`, `backend/app/api/routes/interviews.py`
- **Behavior:**
  - Replaces `_SHARED_MEMORY_CHECKPOINTER` and `_MOCK_CHECKPOINTER` with `get_langgraph_checkpointer(database_url)`.
  - For `postgresql*` URLs, initializes `ConnectionPool` + `PostgresSaver` and runs `saver.setup()` so `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, and `checkpoint_migrations` tables exist.
  - Preserves thread isolation via `configurable.thread_id` scoped to `(user_id, application_id)` / interview session ID.
  - Retains `MemorySaver` automatically when running with `sqlite://` in isolated unit tests.

### 2.3 Private S3/R2 Object Storage
- **Files:** `backend/app/services/storage_service.py`, `backend/app/services/resume_service.py`, `backend/app/api/routes/resumes.py`, `backend/requirements.txt` (`boto3>=1.36.0`), `docker-compose.yml`
- **Behavior:**
  - `ObjectStorageService` uses `boto3` (`s3v4` signature) when `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` are configured, targeting AWS S3, Cloudflare R2, or SeaweedFS (`s3_endpoint_url`).
  - Never sets public ACLs (`ensure_private_bucket()`).
  - `GET /api/v1/resumes/{version_id}/download-url` verifies `ResumeVersion.user_id == current_user.id` and returns a 300-second presigned GET URL (`mode: "s3_presigned"`) when S3 is configured, or the authenticated server download route (`mode: "server_authenticated"`) when using local `.private_storage/` fallback.
  - Existing files in `.private_storage/` are never deleted during storage migration.

### 2.4 Global CSRF Middleware
- **Files:** `backend/app/main.py`, `backend/app/core/config.py`, `frontend/src/lib/api.ts`, `frontend/src/app/page.tsx`
- **Behavior:**
  - Enforces double-submit `X-CSRF-Token` validation for all cookie-authenticated (`access_token` cookie present without Bearer header) `POST`, `PUT`, `PATCH`, and `DELETE` requests under `/api/v1/`, exempting `/api/v1/auth/login`, `/api/v1/auth/register`, and `/api/v1/auth/logout`.
  - Updated frontend `uploadResume` (`FormData`) and `streamChat` (`POST /conversations/{id}/messages`) to include `X-CSRF-Token` from the `csrf_token` cookie alongside existing `apiFetch` calls.

### 2.5 Gemini Production Configuration
- **Files:** `backend/app/core/config.py`, `backend/app/ai/providers.py`, `backend/app/main.py`
- **Behavior:**
  - Configurable `GEMINI_MODEL_FAST`, `GEMINI_MODEL_REASONING`, `GEMINI_EMBEDDING_MODEL`, `LLM_MAX_RETRIES` (default `2`), and `LLM_TIMEOUT_SECONDS` (default `45.0`).
  - `safe_provider_exception_handler` catches upstream LLM quota/rate-limit errors (`429` / `RESOURCE_EXHAUSTED`), timeouts (`504`), and unexpected upstream failures (`500`) with generic client-safe messages, never exposing API keys or silently substituting models.

---

## 3. Verification Results

- **Backend Lint (`ruff check .`):** Passed (0 errors).
- **Backend Test Suite (`pytest -v` with live PostgreSQL 16 + pgvector, live Redis 7, live SeaweedFS S3):** **57 passed, 0 failed, 0 skipped**.
- **Frontend TypeScript (`npx tsc --noEmit`):** Passed (0 errors).
- **Frontend Production Build (`npm run build`):** Passed.
- **Playwright E2E (`npx playwright test` in Chromium):** **1 passed** (covering Auth signup/logout/login, Resume upload/history/export, Chat streaming/history, Application & Advanced Agents with global `X-CSRF-Token` enabled).
