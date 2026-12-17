# AI Career Agent — Project Analysis

**Document Status:** Architecture Review Baseline  
**Date:** 9 December 2026  
**Source Documents Reviewed:** `PRD.md` (v1.0), `SYSTEM_ARCHITECTURE.md` (v1.0), `AGENT_SPECIFICATION.md` (v1.0), and Project Brief  

---

## 1. Executive Understanding of the Product

**AI Career Agent** is a persistent, trustworthy career workspace—not a generic resume builder or automated job-board spammer. Its core promise is:

> **Understand the candidate. Understand the opportunity. Help the candidate prepare honestly and effectively.**

The user supplies a target Job Description (JD) and their career history (via a master resume and structured profile). The system orchestrates a **Hybrid Intelligence** pipeline—combining deterministic Python logic, structured database memory, web research, and bounded LLM workflows—to:
1. Maintain a verified, evidence-backed **Career Profile** and **immutable Resume Version History**.
2. Parse and normalize **Job Descriptions** and evaluate **Candidate–Job Fit** with explicit evidence traceability.
3. Generate **truthful, job-specific tailored resumes** (never fabricating skills, experience, dates, or metrics) with deterministic **ATS-readiness** checks.
4. Conduct **cited Company & Role Research** saved as dated snapshots.
5. Deliver **personalized Interview Preparation**, **text-based Mock Interviews** (with voice mock interviews deferred to a later phase), **Cover Letters**, and **Recruiter Email drafts**.
6. Preserve every application and its generated artifacts as an **immutable historical snapshot** so future master-resume updates never silently alter past applications.
7. Present the entire experience through a **ChatGPT-inspired conversational interface** backed by contextual document/analysis panels and structured workspace views.

---

## 2. Main Functional Modules

| # | Module | Core Responsibilities | Primary Mode |
|---|---|---|---|
| 1 | **Identity, Auth & Privacy** | Registration, login, session management, RBAC/ownership enforcement, consent tracking, data export, and account deletion. | Deterministic |
| 2 | **Conversational Orchestrator & Chat Workspace** | ChatGPT-style thread management, streaming responses (SSE), intent routing, contextual action chips, file attachments in chat, and LangGraph workflow execution with human-in-the-loop (HITL) approval gates. | Hybrid (LangGraph + LLM) |
| 3 | **Career Profile & Provenance Engine** | Structured storage of skills, education, experience, projects, certifications, and links; tracks provenance (`user_entered`, `resume_extracted`, `imported`) and verification status. | Deterministic + LLM extraction |
| 4 | **Immutable Resume Vault** | PDF/DOCX upload, text/layout extraction, SHA-256 deduplication, append-only version history (`original`, `user_updated`, `job_specific`), master-default pointer, and ATS-friendly PDF/DOCX export. | Deterministic |
| 5 | **JD Intake & Fit Analysis** | Text/PDF/DOCX JD parsing, required vs. preferred classification, ambiguity detection, and requirement-by-requirement candidate matching (`evidenced`, `partially_evidenced`, `not_evidenced`, `unclear`). | Hybrid (LLM + Deterministic rubric) |
| 6 | **Truthful Resume Optimization & ATS Readiness** | Tailored resume drafting grounded strictly in verified profile facts, claims-to-evidence mapping, before/after diffing, and deterministic ATS parseability/keyword/layout checklist. | Hybrid (LLM + Deterministic validator) |
| 7 | **Company & Role Research** | Web search over reputable sources, structured briefing (overview, products, news, role context), mandatory URL + date citations, and dated snapshot persistence. | Hybrid (Search tool + LLM synthesis) |
| 8 | **Interview Prep & Mock Interview** | Role/project-grounded question bank (technical, DSA, project deep-dive, behavioral, scenario), rubric-scored text mock interviews with adaptive follow-ups, and practice tracking. | Hybrid (LangGraph cyclic loop + Rubric) |
| 9 | **Supporting Application Materials** | Cover letter and recruiter email drafting strictly aligned with the approved tailored resume and verified profile facts; manual copy/download only (no auto-send). | LLM + Grounding check |
| 10 | **Application History & Activity Timeline** | Full lifecycle tracking (`Preparing` → `Offer`/`Rejected`/etc.), immutable artifact snapshots, search/filter/sort, and audit timeline. | Deterministic |
| 11 | **Career Progress & Skill Development** *(Post-MVP / Phase 2+)* | Cross-application gap aggregation (distinguishing missing resume evidence from genuine skill gaps), user-approved learning roadmaps, and LinkedIn/GitHub profile suggestions. | Hybrid |

---

## 3. Critical Dependencies

1. **LLM Provider & Routing Layer (Google Gemini API / Provider-Agnostic Adapter):**
   - Requires structured output support (JSON Schema / Pydantic tool calling), streaming tokens, and tiered model routing (fast/cheap model for extraction/classification; stronger reasoning model for fit analysis, tailoring, and mock interview evaluation).
   - Must sit behind an internal adapter interface so providers (e.g., Google AI Studio Gemini, OpenAI, Anthropic) can be swapped without rewriting workflows.
2. **Workflow & HITL State Engine (LangGraph + PostgreSQL Checkpointer):**
   - Multi-step workflows pause for user confirmation (e.g., ambiguous JD fields, unverified facts, final resume approval). Requires durable checkpointing in PostgreSQL.
3. **Document Parsing & Export Pipeline:**
   - **Ingestion:** `PyMuPDF` (`fitz`) for PDF text/layout metadata; `python-docx` for DOCX. Must handle multi-column layouts, tables, and malformed files safely.
   - **Export:** Deterministic ATS-clean PDF (e.g., WeasyPrint or ReportLab) and DOCX (`python-docx`) generation from structured resume JSON.
4. **Web Search / Grounding Provider:**
   - Company research depends on a reliable search API (e.g., Tavily, Serper, Brave Search, or Gemini Google Search Grounding) that returns URLs, snippets, and publication dates.
5. **Relational Database (PostgreSQL) & Private Object Storage (S3-Compatible):**
   - PostgreSQL for ACID transactions, JSONB structured facts, and strict ownership isolation; S3/MinIO/R2 for private binary storage with short-lived signed URLs.
6. **Async Task / Streaming Infrastructure:**
   - FastAPI SSE (`StreamingResponse`) for real-time chat and workflow progress; Redis + worker queue (e.g., ARQ or Celery) for long-running research, parsing, and PDF export tasks.

---

## 4. Identified Ambiguities, Conflicts & Open Decisions

These items were identified by cross-referencing `PRD.md`, `SYSTEM_ARCHITECTURE.md`, `AGENT_SPECIFICATION.md`, and the current Project Brief. They should be confirmed before coding begins:

| # | Area | Ambiguity / Conflict | Impact | Recommended Default |
|---|---|---|---|---|
| 1 | **UI Paradigm Shift** | `PRD.md` (§6) and `SYSTEM_ARCHITECTURE.md` (§5) specify a traditional multi-page CRUD dashboard, whereas the Project Brief mandates a **ChatGPT-inspired conversational interface** as the primary UX. | Requires adding `conversations`, `chat_messages`, SSE streaming, and a split-pane contextual artifact drawer to the backend and frontend. | Adopt the **Conversational Workspace** as the primary shell, with sidebar views (`My Applications`, `Resume Library`, `Interview Preparation`, `Career Progress`, `Dashboard`, `Settings`) opening structured views or contextual panels. |
| 2 | **Career Profile Navigation** | `PRD.md` (§6) lists `Career Profile` in the sidebar, but the Project Brief's sidebar list omits it (`New Chat`, `Dashboard`, `My Applications`, `Resume Library`, `Interview Preparation`, `Career Progress`, `Settings`, `Previous conversations`). | Users still need to view/edit verified profile facts directly. | Expose **Career Profile** as a dedicated tab/drawer inside `Settings` and via a quick-access profile chip at the bottom of the left sidebar (like ChatGPT's user menu) + conversational profile updates. |
| 3 | **LLM & Search Providers** | `SYSTEM_ARCHITECTURE.md` (§16) leaves model and search providers open. You offered a **Google AI Studio API key** (`Gemini`). | Determines SDK choice (`google-genai` / `langchain-google-genai`), rate limits, and whether Gemini Search Grounding or Tavily/Serper is used. | Use **Google Gemini API** (via a provider-agnostic `LLMProvider` adapter) as the initial provider + **Tavily** or **Gemini Google Search Grounding** for Company Research. |
| 4 | **Authentication Provider** | `SYSTEM_ARCHITECTURE.md` (§12, §16) mentions "trusted auth solution or Argon2id + HttpOnly cookies" without choosing one. | Affects user table schema, CSRF handling, and frontend auth flow. | First-party auth in FastAPI (**Argon2id** + **HttpOnly, Secure, SameSite=Lax cookies** + refresh token rotation) for zero external vendor lock-in, with optional Google OAuth later. |
| 5 | **Multiple Career Profiles** | `PRD.md` (§12) asks whether users can maintain multiple career profiles (e.g., "Backend Engineer" vs. "ML Engineer"). | Affects `career_profiles` cardinality (`1:1` vs. `1:N` with `users`). | Design the schema as `1:N` (`user_id` FK on `career_profiles`) while exposing a single default profile in the MVP UI—zero migration pain if multi-profile is enabled later. |
| 6 | **MVP Scope Boundary** | The Project Brief lists *Skill gap analysis, Learning roadmaps, LinkedIn/GitHub suggestions, Career progress tracking* alongside MVP features, whereas `PRD.md` (§10) and `AGENT_SPECIFICATION.md` (§9) defer them to Post-MVP. | Risk of overbuilding Phase 1 before core resume/fit/research/interview flows are rock-solid. | Keep the **navigation items** visible in the UI, deliver the core application/resume/research/interview loop in **Phases 1–4**, and deliver Career Progress, Skill Roadmaps, and LinkedIn/GitHub in **Phase 5**. |
| 7 | **Data Residency & Retention** | `PRD.md` (§12) leaves hosting region, file retention, and mentor-sharing undecided. | Affects S3 lifecycle rules and export/share endpoints. | Default to user-initiated deletion (hard delete + S3 purge within 24h) and single-user private access (no mentor sharing in MVP). |
