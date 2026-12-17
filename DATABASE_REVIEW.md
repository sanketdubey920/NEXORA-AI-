# AI Career Agent — Database Review & Schema Design

**Document Status:** Database Architecture Specification  
**Database Engine:** PostgreSQL 16+  
**Date:** 9 December 2026  

---

## 1. Review of Baseline Schema (`SYSTEM_ARCHITECTURE.md` §6)

The baseline conceptual schema establishes strong foundations—UUID primary keys, JSONB for flexible structured facts, and immutable `resume_versions`. However, cross-referencing against `PRD.md` (§7) and the **ChatGPT-inspired Conversational UI** reveals several critical gaps that must be resolved before migrations are written:

1. **Missing Conversational Entities:** `conversations`, `chat_messages`, and `message_attachments` (or `uploaded_files`) are required to persist chat threads, file uploads in chat, contextual panel payloads, and HITL approval states.
2. **Missing `user_id` on Child Tables:** Tables like `job_descriptions`, `analyses`, and `interview_answers` lacked a direct `user_id` column in the conceptual draft, forcing multi-table joins for ownership verification and complicating PostgreSQL Row-Level Security (RLS).
3. **Mutable Flag on Immutable Table:** `resume_versions.is_master_candidate` is mutable state on an otherwise immutable table. Moving the master pointer to `career_profiles.default_resume_version_id` keeps `resume_versions` **100% append-only**.
4. **Missing Core PRD Entities:** `consent_records` (for privacy/voice/AI consent), `audit_logs` (security & deletion audit), `interview_questions`, `learning_plans`, and `learning_items` were omitted or underspecified.
5. **Missing Workflow State Table:** `workflow_runs` is needed to link `conversations` and `job_applications` to LangGraph `thread_id` checkpoints.

---

## 2. Core Database Entities & Columns

### 2.1 Identity, Privacy & Audit
- **`users`**: `id (UUID PK)`, `email (CITEXT, UNIQUE)`, `password_hash (TEXT, Argon2id)`, `full_name`, `account_status (active | suspended | pending_deletion)`, `created_at`, `updated_at`, `last_login_at`.
- **`user_sessions`**: `id (UUID PK)`, `user_id (FK -> users)`, `refresh_token_hash (UNIQUE)`, `expires_at`, `revoked_at`, `user_agent`, `ip_hash`, `created_at`.
- **`consent_records`**: `id (UUID PK)`, `user_id (FK -> users)`, `consent_type (data_processing | web_research | voice_recording)`, `granted (BOOLEAN)`, `policy_version`, `created_at`.
- **`audit_logs`**: `id (UUID PK)`, `user_id (FK -> users, nullable on deletion)`, `action (login | resume_upload | artifact_approved | data_export | account_delete)`, `resource_type`, `resource_id`, `safe_metadata (JSONB — zero PII)`, `created_at`.

### 2.2 Career Profile & Provenance
- **`career_profiles`**: `id (UUID PK)`, `user_id (FK -> users)`, `profile_name (default: 'Primary')`, `display_name`, `contact_info (JSONB — encrypted/restricted)`, `summary`, `preferences (JSONB)`, `default_resume_version_id (UUID FK -> resume_versions, nullable)`, `created_at`, `updated_at`.
- **`profile_facts`**: `id (UUID PK)`, `profile_id (FK -> career_profiles)`, `user_id (FK -> users)`, `category (skill | education | project | experience | certification | achievement | link)`, `structured_value (JSONB)`, `source_type (user_entered | resume_extracted | imported)`, `source_resume_version_id (FK -> resume_versions, nullable)`, `evidence_reference (TEXT)`, `verification_status (pending_review | verified | rejected)`, `created_at`, `updated_at`.

### 2.3 Immutable Resume Vault & File Storage
- **`uploaded_files`**: `id (UUID PK)`, `user_id (FK -> users)`, `original_filename (sanitized)`, `mime_type`, `file_size_bytes`, `sha256_hash`, `object_storage_key (UUID-based S3 key)`, `scan_status (pending | clean | rejected)`, `purpose (resume | job_description | chat_attachment)`, `created_at`.
- **`resume_documents`**: `id (UUID PK)`, `user_id (FK -> users)`, `label`, `created_at`. *(Logical resume family.)*
- **`resume_versions`** *(Strictly Immutable)*:
  - `id (UUID PK)`, `document_id (FK -> resume_documents)`, `user_id (FK -> users)`
  - `version_number (INT)`, `version_type (original | user_updated | job_specific)`
  - `source_resume_version_id (FK -> resume_versions, nullable)`
  - `application_id (FK -> job_applications, nullable)`
  - `company_name (nullable)`, `role_title (nullable)`
  - `uploaded_file_id (FK -> uploaded_files, nullable)`, `object_storage_key (TEXT)`
  - `extracted_content (JSONB)`, `content_hash (CHAR(64))`
  - `generation_metadata (JSONB — model, workflow_version, claims_to_evidence)`
  - `created_at (TIMESTAMPTZ)`

### 2.4 Applications, JDs, Analyses & Artifacts
- **`job_applications`**: `id (UUID PK)`, `user_id (FK -> users)`, `company_name`, `role_title`, `location`, `status (preparing | ready_to_apply | applied | assessment | interview | offer | rejected | withdrawn | on_hold)`, `selected_resume_version_id (FK -> resume_versions)`, `approved_resume_version_id (FK -> resume_versions, nullable)`, `notes`, `applied_at`, `created_at`, `updated_at`.
- **`job_descriptions`**: `id (UUID PK)`, `application_id (FK -> job_applications, UNIQUE)`, `user_id (FK -> users)`, `original_text (TEXT)`, `source_file_id (FK -> uploaded_files, nullable)`, `normalized_requirements (JSONB)`, `extraction_confirmed (BOOLEAN)`, `created_at`.
- **`analyses`**: `id (UUID PK)`, `application_id (FK -> job_applications)`, `user_id (FK -> users)`, `analysis_type (jd_analysis | fit_analysis | ats_readiness)`, `result (JSONB)`, `evidence (JSONB)`, `workflow_version`, `created_at`.
- **`generated_artifacts`**: `id (UUID PK)`, `application_id (FK -> job_applications)`, `user_id (FK -> users)`, `artifact_type (tailored_resume | cover_letter | recruiter_email | interview_pack | company_research)`, `version_number (INT)`, `source_references (JSONB)`, `content (JSONB)`, `object_storage_key (nullable)`, `content_hash (CHAR(64))`, `model_metadata (JSONB)`, `approval_status (draft | approved | superseded)`, `created_at`.
- **`application_activities`**: `id (UUID PK)`, `application_id (FK -> job_applications)`, `user_id (FK -> users)`, `activity_type`, `safe_metadata (JSONB)`, `created_at`.

### 2.5 Conversational Interface & Workflows
- **`conversations`**: `id (UUID PK)`, `user_id (FK -> users)`, `application_id (FK -> job_applications, nullable)`, `title`, `is_archived (BOOLEAN)`, `created_at`, `updated_at`.
- **`chat_messages`**: `id (UUID PK)`, `conversation_id (FK -> conversations)`, `user_id (FK -> users)`, `role (user | assistant | system_event)`, `content_markdown (TEXT)`, `attachment_file_ids (UUID[])`, `panel_payload (JSONB, nullable — triggers/updates contextual panel)`, `approval_gate (JSONB, nullable — HITL action payload & resolution)`, `model_metadata (JSONB, nullable)`, `created_at`.
- **`workflow_runs`**: `id (UUID PK)`, `user_id (FK -> users)`, `conversation_id (FK -> conversations, nullable)`, `application_id (FK -> job_applications, nullable)`, `workflow_name`, `langgraph_thread_id (TEXT, UNIQUE)`, `status (running | waiting_approval | completed | failed | cancelled)`, `current_step`, `error_category (nullable)`, `created_at`, `updated_at`.

*(Plus LangGraph's standard `checkpoints`, `checkpoint_blobs`, and `checkpoint_writes` tables managed by `langgraph-checkpoint-postgres`.)*

### 2.6 Interview Prep, Mock Interviews & Career Progress
- **`interview_questions`**: `id (UUID PK)`, `application_id (FK -> job_applications)`, `user_id (FK -> users)`, `category (technical | coding_dsa | project_deep_dive | behavioral | scenario | company_context)`, `difficulty`, `priority`, `question_text`, `answer_framework (JSONB)`, `is_practiced (BOOLEAN)`, `user_notes (TEXT)`, `created_at`.
- **`interview_sessions`**: `id (UUID PK)`, `application_id (FK -> job_applications)`, `user_id (FK -> users)`, `conversation_id (FK -> conversations, nullable)`, `mode (text | voice)`, `category`, `status (in_progress | completed)`, `overall_summary (JSONB)`, `created_at`, `completed_at`.
- **`interview_answers`**: `id (UUID PK)`, `session_id (FK -> interview_sessions)`, `question_id (FK -> interview_questions, nullable)`, `user_id (FK -> users)`, `question_text`, `user_answer_text`, `rubric_scores (JSONB)`, `feedback_markdown`, `created_at`.
- **`learning_plans`** & **`learning_items`**: `id (UUID PK)`, `user_id (FK -> users)`, `title`, `status`, `target_skill`, `gap_type (missing_evidence | genuine_gap)`, `milestones (JSONB)`, `progress_pct`, `created_at`, `updated_at`.

---

## 3. Entity Relationship Diagram

```mermaid
erDiagram
    users ||--o{ career_profiles : owns
    users ||--o{ resume_documents : owns
    users ||--o{ job_applications : owns
    users ||--o{ conversations : owns
    users ||--o{ uploaded_files : uploads

    career_profiles ||--o{ profile_facts : contains
    career_profiles o|--o| resume_versions : "default_resume_version_id"

    resume_documents ||--o{ resume_versions : versions
    resume_versions ||--o| resume_versions : "source_resume_version_id"

    job_applications ||--|| job_descriptions : has
    job_applications }o--|| resume_versions : "selected_resume_version_id"
    job_applications }o--o| resume_versions : "approved_resume_version_id"
    job_applications ||--o{ analyses : has
    job_applications ||--o{ generated_artifacts : produces
    job_applications ||--o{ interview_questions : generates
    job_applications ||--o{ interview_sessions : hosts
    job_applications ||--o{ application_activities : logs

    conversations ||--o{ chat_messages : contains
    conversations }o--o| job_applications : "scoped_to"
    conversations ||--o{ workflow_runs : triggers

    interview_sessions ||--o{ interview_answers : records
```

---

## 4. Indexing Strategy

1. **Tenant + Recency Queries (Hot Paths):**
   - `CREATE INDEX idx_conversations_user_updated ON conversations (user_id, updated_at DESC) WHERE NOT is_archived;`
   - `CREATE INDEX idx_chat_messages_conv_created ON chat_messages (conversation_id, created_at ASC);`
   - `CREATE INDEX idx_applications_user_status_created ON job_applications (user_id, status, created_at DESC);`
   - `CREATE INDEX idx_resume_versions_user_doc ON resume_versions (user_id, document_id, version_number DESC);`
2. **Uniqueness & Integrity Constraints:**
   - `UNIQUE (document_id, version_number)` on `resume_versions` (prevents race-condition duplicate version numbers).
   - `UNIQUE (user_id, sha256_hash)` on `uploaded_files` (optional per-user deduplication).
   - `UNIQUE (application_id, artifact_type, version_number)` on `generated_artifacts`.
3. **JSONB Indexing (Selective):**
   - Add `GIN` index on `profile_facts (structured_value)` only for verified facts (`WHERE verification_status = 'verified'`) to speed up skill/fact lookups.
   - Avoid blanket GIN indexes on large text/artifact JSONB blobs to prevent write amplification.

---

## 5. Data Isolation & Security Controls

1. **Mandatory `user_id` on Every User-Owned Table:** Every query in the repository layer must require `user_id: UUID` as an explicit parameter and filter `WHERE user_id = :user_id`.
2. **PostgreSQL Row-Level Security (Defense-in-Depth):**
   - Enable `ALTER TABLE <table_name> ENABLE ROW LEVEL SECURITY;` on all user-owned tables.
   - Set `SET LOCAL app.current_user_id = '<uuid>';` per database transaction in FastAPI's DB dependency so even a buggy query cannot leak cross-tenant rows.
3. **Account Deletion & Retention:**
   - User-requested deletion marks `users.account_status = 'pending_deletion'`, immediately revokes sessions, enqueues an async purge job that deletes S3 objects, LangGraph checkpoints, and relational rows (`ON DELETE CASCADE`), and anonymizes `audit_logs` (`user_id = NULL`).

---

## 6. Resume Versioning Enforcement

To guarantee the business rule **"Never overwrite previous resume versions"**:

1. **Database-Level Immutability Trigger:**
   Attach a `BEFORE UPDATE OR DELETE` trigger on `resume_versions` that raises an exception if any row is updated (except during explicit account cascade deletion). Because `default_resume_version_id` lives on `career_profiles`, `resume_versions` rows **never** need to be updated!
2. **Snapshot Isolation on Applications:**
   `job_applications` stores foreign keys to specific `resume_versions.id` (`selected_resume_version_id` and `approved_resume_version_id`), **never** to `resume_documents.id` or `career_profiles.default_resume_version_id`.
3. **Content-Addressable Integrity:**
   Compute `content_hash` (SHA-256 of canonicalized structured JSON + binary) at creation time so any tampering or corruption is detectable.
