# Production Environment Guide — Meridian Career AI

This guide documents all required environment variables, database/checkpoint setup, CSRF lifecycle, and Gemini LLM configuration for multi-replica production deployment.

---

## 1. Backend Environment Variables (`backend/.env`)

Never commit `.env` files to version control. Configure secrets via your secret manager or platform environment variables.

| Variable | Required | Default / Example | Purpose |
| :--- | :--- | :--- | :--- |
| `ENVIRONMENT` | Yes | `production` | Enables strict startup checks (rejects default `JWT_SECRET_KEY`) |
| `JWT_SECRET_KEY` | Yes | 64+ char random hex | Signs access and refresh JWTs |
| `DATABASE_URL` | Yes | `postgresql+psycopg://<user>:<pass>@<host>:5432/<db>` | Primary PostgreSQL + `pgvector` + LangGraph `PostgresSaver` connection |
| `REDIS_URL` | Yes | `rediss://:<pass>@<host>:6379/0` | Shared sliding-window rate limiting |
| `RATE_LIMIT_FAIL_OPEN` | No | `false` (prod) / `true` (dev) | Controls behavior if Redis is unreachable |
| `ENFORCE_CSRF` | Yes | `true` | Global `X-CSRF-Token` validation for cookie-auth mutations |
| `CORS_ORIGINS` | Yes | `["https://app.example.com"]` | Allowed frontend origins with `allow_credentials=True` |
| `LLM_PROVIDER` | Yes | `gemini` | Active LLM provider |
| `GOOGLE_API_KEY` | Yes | `<billing-enabled-key>` | Backend-only Google Gemini API key |
| `GEMINI_MODEL_FAST` | No | `gemini-3.5-flash-lite` | Fast structured extraction / routing model |
| `GEMINI_MODEL_REASONING` | No | `gemini-3.5-flash` | Reasoning / tailoring / interview model |
| `GEMINI_EMBEDDING_MODEL` | No | `gemini-embedding-001` | 768-dim embedding model for `pgvector` |
| `LLM_MAX_RETRIES` | No | `2` | Bounded retry count on transient provider errors |
| `LLM_TIMEOUT_SECONDS` | No | `45.0` | Upstream LLM request timeout |
| `TAVILY_API_KEY` | Optional | `<tavily-key>` | Required only if live Tavily web search is enabled for Company Research |
| `S3_ENDPOINT_URL` | Optional | `https://<account>.r2.cloudflarestorage.com` | Custom endpoint for R2 / SeaweedFS (omit for AWS S3) |
| `S3_ACCESS_KEY_ID` | Yes (prod) | `<key-id>` | Private object storage access key |
| `S3_SECRET_ACCESS_KEY` | Yes (prod) | `<secret>` | Private object storage secret key |
| `S3_BUCKET_NAME` | Yes (prod) | `career-agent-private` | Private bucket for resumes/documents |
| `S3_REGION` | No | `us-east-1` | Bucket region (`auto` for Cloudflare R2) |

---

## 2. Frontend Environment Variables (`frontend/.env.local`)

```env
NEXT_PUBLIC_API_URL=https://api.example.com/api/v1
```

In production, serve frontend and backend under the same eTLD+1 site (for example `app.example.com` and `api.example.com`, or reverse-proxied `/api/v1` on the same origin) so `HttpOnly; SameSite=Lax` auth cookies and the `csrf_token` cookie work reliably across all browsers.

---

## 3. PostgreSQL & LangGraph Checkpointer Setup

1. Run Alembic migrations before starting application replicas:
   ```bash
   cd backend
   alembic upgrade head
   ```
2. Verify `vector` (`pgvector`) extension is enabled in the target database (`CREATE EXTENSION IF NOT EXISTS vector;`).
3. On startup / first graph invocation, `get_langgraph_checkpointer()` (`backend/app/ai/checkpointer.py`) connects via `psycopg_pool.ConnectionPool` and runs `PostgresSaver.setup()` to create LangGraph's checkpoint tables idempotently.

---

## 4. Global CSRF Token Lifecycle

1. On `POST /api/v1/auth/login` or `POST /api/v1/auth/register`, the backend sets:
   - `access_token` (`HttpOnly`, `SameSite=Lax`, `Secure` in production)
   - `refresh_token` (`HttpOnly`, `SameSite=Lax`, `Secure` in production)
   - `csrf_token` (non-`HttpOnly` double-submit token readable by same-origin JS)
2. For every mutating request (`POST`, `PUT`, `PATCH`, `DELETE`) under `/api/v1/` (except `/auth/login`, `/auth/register`, `/auth/logout`), `security_rate_limit_and_csrf` middleware verifies that the `X-CSRF-Token` request header matches the `csrf_token` cookie via constant-time comparison (`hmac.compare_digest`).
3. Missing or mismatched tokens return `403 Forbidden` before reaching route handlers.

---

## 5. Gemini API Quota & Error Handling

- `ChatGoogleGenerativeAI` is configured with `max_retries=cfg.llm_max_retries` and `timeout=cfg.llm_timeout_seconds`.
- The backend **never** silently substitutes another model if the configured model fails or hits quota.
- `safe_provider_exception_handler` in `backend/app/main.py` converts upstream `429`/`RESOURCE_EXHAUSTED` errors into `429`, timeouts into `504`, and other provider failures into `500` without exposing API keys or stack traces.
