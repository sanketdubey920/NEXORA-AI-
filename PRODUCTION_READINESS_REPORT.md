# AI Career Agent — Production Readiness Report (Independent Audit)

**Date:** 9 December 2026  
**Overall Verdict:** **CONDITIONAL GO (Single-Instance Staging / Beta) — NO-GO for Multi-Replica Production Until Blockers Below Are Resolved**

---

## 1. Verified Capabilities (Evidence-Backed)
| Capability | Verification Evidence |
|---|---|
| **PostgreSQL 16 + `pgvector` 1.0.0** | Live Docker `career_agent_postgres` (`PostgreSQL 16.16`, `vector 1.0.0`, `HNSW` cosine index) |
| **Alembic Migrations** | Live `upgrade head` and `downgrade base` -> `upgrade head` verified on PostgreSQL |
| **Live Gemini Embeddings RAG** | `gemini-embedding-001` (768-dim) + live `pgvector` Precision/Version/Isolation test passed |
| **Health & Readiness Probes** | `/health`, `/api/v1/health`, `/api/v1/health/ready` (`SELECT 1` DB check) tested |
| **Secret & Log Redaction** | `backend/.env` and `.private_storage/` gitignored; `SensitiveDataFilter` tested |
| **Tavily Resilience** | Tested missing key, HTTP 401 invalid key, timeout, malformed JSON, SSRF URL filtering, and valid citation/date preservation |

## 2. Implemented-but-Not-Fully-Tested / Architectural Limitations
1. **Rate Limiting Is Process-Local (Multi-Replica Blocker):** `_RATE_LIMIT_BUCKETS` in `backend/app/main.py` is an in-memory `defaultdict(deque)` per Python process. It is **not** Redis-backed and **not** shared across multiple Uvicorn/Gunicorn workers or containers.
2. **LangGraph Checkpointer (`MemorySaver`):** Workflow HITL state (`application_workflow_service.py`, `interviews.py`) currently uses `MemorySaver` in-process. Multi-replica deployments or server restarts require switching to `PostgresSaver` (`langgraph-checkpoint-postgres`, already in `requirements.txt`).
3. **Private Object Storage:** Resume binaries are stored in local `.private_storage/` rather than S3/R2 (`boto3` adapter pending for stateless containers).
4. **LLM Free-Tier Quota:** Live E2E testing encountered Google AI Studio Free-Tier `RESOURCE_EXHAUSTED` (`20 RPD`) on `gemini-3.5-flash` after heavy testing; production requires a billed Gemini tier + graceful `503`/`429` error mapping on workflow endpoints.
5. **Voice Mock Interviews:** Backend consent enforcement (`403` without `ConsentRecord`), session history, and rubric summary persistence are verified in `pytest`; browser `SpeechRecognition` / `speechSynthesis` / microphone permissions are implemented in `ContextualPanel.tsx` but **not** cross-browser tested (Chromium/Firefox/Safari) with live audio hardware.

## 3. GO / NO-GO Recommendation
- **Single-Instance Staging / Controlled User Beta:** **GO**
- **Multi-Replica Public Production:** **NO-GO** until Redis-backed rate limiting, `PostgresSaver` checkpointing, S3 object storage, and billed LLM quota/error handling are enabled.
