# AI Career Agent — Security Audit Report (Independent Verification)

**Date:** 9 December 2026  

---

## 1. Verified Security Controls
| Control | Evidence / Test |
|---|---|
| **IDOR & Cross-User Isolation** | Verified `404` across `resumes`, `applications`, `conversations`, `research`, and `learning-items` (`test_resumes.py`, `test_applications_and_chat.py`, `test_advanced_agents.py`) |
| **PostgreSQL Row-Level Security (RLS)** | Verified live with non-superuser `rls_test_role` and `SELECT set_config('app.current_user_id', :uid, true)` (`test_pgvector_rag.py`) |
| **File Upload Validation** | Verified 10 MB chunked size limit (`413`), magic-byte checks (`%PDF-`, `PK\x03\x04`), DOCX 50 MB zip-bomb limit, 20-page PDF limit |
| **CORS** | Verified `http://localhost:3000` allowed and `https://evil.example.com` rejected (`test_audit_security_and_tavily.py`) |
| **CSRF** | Verified `X-CSRF-Token` double-submit enforcement on `/api/v1/auth/refresh` (`test_auth.py`, `test_core.py`); frontend `apiFetch` attaches `X-CSRF-Token` on API calls |
| **SSE Authorization** | Verified unauthenticated `POST /conversations/{id}/messages` returns `401` and cross-user returns `404` (`test_audit_security_and_tavily.py`, `test_applications_and_chat.py`) |
| **SSRF Protection** | Verified `http://`, `file://`, `localhost`, `127.0.0.1`, `169.254.169.254`, `10.0.0.5`, `[::1]`, `.local` blocked (`test_advanced_agents.py`) |
| **Prompt Injection & Grounding** | XML untrusted delimiters + Pydantic schemas + `ClaimGroundingValidator` catching fabricated IDs and unsupported numeric metrics (`test_advanced_agents.py`) |
| **Rate Limiting** | Verified `429 Rate limit exceeded` after 120 requests in 60s (`test_audit_security_and_tavily.py`) — **process-local only** |
| **Secret & Log Redaction** | Verified `SensitiveDataFilter` masks `Bearer`, `AIza`, `AQ.`, `tvly-`, and emails (`test_core.py`); `backend/.env` gitignored |

## 2. Security Limitations / Open Items
1. **CSRF Scope:** `X-CSRF-Token` is strictly enforced on `/api/v1/auth/refresh`; other cookie-authenticated mutating routes rely on `SameSite=Lax` cookies + CORS origin allowlist. Enforcing `X-CSRF-Token` globally in middleware is recommended before production.
2. **Process-Local Rate Limiter:** Must be backed by Redis before scaling beyond 1 worker process.
