# AI Career Agent — Deployment Guide

**Date:** 9 December 2026  

---

## 1. Local Development & Verification Stack
1. **Start PostgreSQL 16 + `pgvector` (plus Redis/MinIO when needed):**
   ```powershell
   docker compose up -d postgres redis minio
   ```
   *(PostgreSQL is exposed on host port `5433` to avoid colliding with any local Windows PostgreSQL on `5432`.)*
2. **Backend Setup & Migrations:**
   ```powershell
   cd backend
   copy ..\.env.example .env
   # Set GEMINI_API_KEY, JWT_SECRET_KEY, and optional TAVILY_API_KEY in .env
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\uvicorn.exe app.main:app --host localhost --port 8000
   ```
3. **Frontend Setup:**
   ```powershell
   cd frontend
   npm install
   npm run build
   npm run start
   ```

## 2. Production Hardening Requirements (Before Multi-Replica Launch)
1. **Upgrade Gemini API Tier:** Free Tier is capped at 20 RPD on reasoning models (`gemini-3.5-flash`).
2. **Switch Rate Limiter to Redis:** Replace `_RATE_LIMIT_BUCKETS` in `backend/app/main.py` with Redis-backed sliding-window limits.
3. **Switch Checkpointer to `PostgresSaver`:** Replace `MemorySaver` in `application_workflow_service.py` and `interviews.py`.
4. **Enable S3 Object Storage:** Point `resume_service.py` to S3/R2/MinIO using `S3_*` environment variables and set `COOKIE_SECURE=true`, `ENVIRONMENT=production`.
