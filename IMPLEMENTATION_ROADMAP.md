# AI Career Agent — Implementation Roadmap

**Document Status:** Phased Delivery Plan  
**Date:** 9 December 2026  
**Approach:** Incremental, security-first vertical slices with automated tests at every phase.

---

## 1. Development Phases & Dependencies

```text
[Phase 0: Infra, DB, Auth & Security Baseline]
                    |
                    v
[Phase 1: Career Profile, File Vault & Immutable Resume Versioning]
                    |
                    v
[Phase 2: Conversational Shell (SSE) + JD Intake & Fit Analysis]
                    |
                    v
[Phase 3: Truthful Resume Optimization, ATS Readiness & Export]
                    |
                    v
[Phase 4: Company Research, Interview Prep, Mock Interview & Docs]
                    |
                    v
[Phase 5: Career Progress, Skill Roadmaps, LinkedIn/GitHub & Voice]
```

---

## 2. Phase-by-Phase Breakdown

### Phase 0: Foundation, Security & Infrastructure
- **Modules:**
  - `backend/`: FastAPI skeleton, `config.py` (Pydantic Settings), structured logging with PII/secret redaction, health checks, Alembic migrations, PostgreSQL + Redis + MinIO (S3) via Docker Compose.
  - `backend/app/core/`: Auth (`Argon2id`, `HttpOnly` cookie sessions + refresh rotation, CSRF protection), `permissions.py` (ownership middleware + PostgreSQL RLS session setter), rate limiting.
  - `frontend/`: Next.js App Router + TypeScript + Tailwind + `shadcn/ui` + custom brand theme + Auth pages (`login`, `register`).
- **Acceptance Criteria:**
  - Users can register, log in, log out, and refresh sessions securely.
  - Cross-user IDOR test suite passes (User A cannot read/mutate User B's records).
  - CI pipeline runs `ruff`, `mypy`, `pytest`, `eslint`, and `tsc --noEmit`.

### Phase 1: Career Profile & Immutable Resume Vault
- **Dependencies:** Phase 0.
- **Modules:**
  - `tools/document_parser.py`: Magic-byte validation, zip-bomb/page-limit guards, `PyMuPDF` & `python-docx` extraction.
  - `services/resume_service.py` & `services/profile_service.py`: Private S3 upload + short-lived presigned download URLs, SHA-256 hashing, PostgreSQL immutability trigger on `resume_versions`, `default_resume_version_id` pointer on `career_profiles`.
  - `workflows/onboarding_graph.py` (LangGraph): Parse uploaded resume → extract structured `profile_facts` via Gemini adapter → HITL confirmation gate → save verified facts.
  - `frontend/`: `Resume Library` view + `Settings / Career Profile` editor.
- **Acceptance Criteria:**
  - Uploading a PDF/DOCX creates an immutable `original` or `user_updated` version; DB `UPDATE`/`DELETE` on `resume_versions` fails at the trigger level.
  - Malformed/polyglot/oversized files are rejected cleanly.
  - Extracted facts require user confirmation before being marked `verified`.

### Phase 2: Conversational Workspace, JD Intake & Fit Analysis
- **Dependencies:** Phase 1.
- **Modules:**
  - `api/routes/conversations.py`: Conversation CRUD + `POST /conversations/{id}/messages` SSE streaming endpoint.
  - `agents/orchestrator.py`: Intent router + `ApplicationPackGraph` (Part 1: JD Analysis + Fit Analysis).
  - `services/application_service.py`: `job_applications` CRUD, `job_descriptions`, `analyses`, and `application_activities`.
  - `frontend/`: ChatGPT-inspired 3-pane shell (Left Sidebar, Welcome Screen, Message Stream with safe Markdown, Message Composer with file upload, Right Contextual Panel for **JD Analysis** and **Fit & Gap Analysis**, plus `My Applications` & `Dashboard` views).
- **Acceptance Criteria:**
  - User can paste or upload a JD in chat; responses stream smoothly via SSE.
  - Required vs. preferred qualifications and ambiguities are surfaced for confirmation.
  - Fit analysis maps every requirement to `profile_facts` evidence and distinguishes *"not on resume"* from *"missing skill"*.

### Phase 3: Truthful Resume Optimization, ATS Readiness & Export
- **Dependencies:** Phase 2.
- **Modules:**
  - `agents/resume_optimization/`: Generates tailored resume draft + `claims_to_evidence` map + before/after change log.
  - `services/claim_grounding_validator.py` (Deterministic): Verifies every claim ID, date, title, company, and numeric metric against verified `profile_facts` / source resume.
  - `services/ats_readiness_engine.py` (Deterministic): Parseability, standard headings, dates, contact info, layout, and keyword alignment rubric.
  - `tools/export_pdf.py` & `tools/export_docx.py`: Clean, ATS-readable PDF/DOCX rendering stored in S3.
  - `frontend/`: Contextual **Resume Preview & Diff Panel**, **ATS-Readiness Report Panel**, and inline **HITL Approval Gate** card in chat.
- **Acceptance Criteria:**
  - Unsupported claims or invented metrics are blocked by the deterministic validator and flagged for user input.
  - Approving a draft saves a new immutable `job_specific` `resume_versions` row linked to the application.
  - **Regression Test:** Updating the master resume afterward does **not** alter any previously saved application's resume or artifacts.

### Phase 4: Company Research, Interview Prep, Mock Interviews & Supporting Docs
- **Dependencies:** Phase 3.
- **Modules:**
  - `tools/web_search.py` (with SSRF protection & domain/date extraction) + `agents/company_research/`: Produces cited, dated `CompanyResearchSnapshot` (cached safely for public company overviews).
  - `agents/interview_prep/`: Categorized question bank grounded in JD + user's actual projects + research.
  - `workflows/mock_interview_graph.py` (LangGraph cyclic loop): One-question-at-a-time text mock interview with transparent 5-dimension rubric evaluation and adaptive follow-ups.
  - `agents/supporting_docs/`: Cover letter & recruiter email drafts strictly consistent with the approved tailored resume.
  - `frontend/`: Contextual panels for **Company Research**, **Interview Prep**, **Application Info**, and the `Interview Preparation` sidebar view.
- **Acceptance Criteria:**
  - Every material company claim includes a valid, clickable source URL and date.
  - Text mock interview completes a multi-turn session, scores against the rubric, and saves progress.
  - Cover letters and emails are never sent automatically and contain zero unverified claims.

### Phase 5: Career Progress, Skill Roadmaps, LinkedIn/GitHub & Voice (Post-MVP)
- **Dependencies:** Phase 4.
- **Modules:**
  - Cross-application gap aggregator + user-approved `learning_plans` / `learning_items`.
  - LinkedIn & GitHub profile/README suggestion workflow (user-supplied URLs/text only, SSRF-safe, manual apply).
  - `Career Progress` sidebar view & charts.
  - Voice-based mock interview mode (explicit `consent_records`, WebRTC/audio streaming, latency & accessibility testing).
- **Acceptance Criteria:**
  - Learning plans distinguish missing evidence from genuine skill gaps.
  - Voice mode cannot activate without an explicit recorded consent entry.

---

## 3. Testing & Evaluation Strategy

| Test Layer | Scope & Tools | Release Gate |
|---|---|---|
| **Unit Tests** | `pytest`: parsers, SHA-256 hashing, ATS rules, `ClaimGroundingValidator`, Pydantic schemas, permission helpers. | 100% pass, >= 85% coverage on core services |
| **Integration Tests** | `pytest` + Testcontainers (Postgres, Redis, MinIO): RLS, immutability triggers, S3 presigned URLs, LangGraph checkpointing. | 100% pass |
| **Security Tests** | Cross-tenant IDOR, SQLi, zip-bomb/malformed file upload, SSRF blocklist, XSS in Markdown, prompt-injection adversarial suite. | **Zero critical/high failures (Hard Release Blocker)** |
| **AI / Evaluation Tests** | Curated synthetic dataset: JD extraction accuracy, 0% unsupported claim rate in tailored resumes, citation validity, rubric consistency. | **0% unsupported claim rate (Hard Release Blocker)** |
| **E2E Tests** | `Playwright`: Register → Upload master resume → New chat + JD → Fit analysis → Approve tailored resume → Research & Mock Interview → Verify history immutability. | 100% pass on critical path |

---

## 4. Pre-Implementation Checklist (Waiting on Your Confirmation)

Before Phase 0 coding begins, please confirm:
1. **Google AI Studio (Gemini API):** Confirm using Gemini (`google-genai`) as the initial LLM provider behind our provider-agnostic adapter (and whether you have a preferred model tier, e.g., `gemini-2.5-flash` + `gemini-2.5-pro`).
2. **Web Search Provider:** Confirm whether to use **Gemini Google Search Grounding** or a dedicated search API (**Tavily** / **Serper**) for Company Research.
3. **Auth & Hosting Preferences:** Confirm first-party FastAPI auth (Argon2id + HttpOnly cookies) vs. OAuth/managed auth, and whether local development will use Docker Compose (PostgreSQL + Redis + MinIO).
