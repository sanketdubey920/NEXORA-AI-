"""Job application, JD, analyses, artifacts, interview, and learning plan ORM models."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class JobApplication(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Self-contained application snapshot linked to immutable resume versions."""

    __tablename__ = "job_applications"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role_title: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="preparing", index=True, nullable=False)
    selected_resume_version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    approved_resume_version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JobDescription(Base, UUIDPrimaryKeyMixin):
    """Original and normalized job description for an application."""

    __tablename__ = "job_descriptions"

    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_file_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True
    )
    normalized_requirements: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    extraction_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class Analysis(Base, UUIDPrimaryKeyMixin):
    """Structured analysis output (jd_analysis, fit_analysis, ats_readiness)."""

    __tablename__ = "analyses"

    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    analysis_type: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(32), default="1.0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class GeneratedArtifact(Base, UUIDPrimaryKeyMixin):
    """Versioned generated application artifact (cover letter, research, interview pack, etc.)."""

    __tablename__ = "generated_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "application_id", "artifact_type", "version_number", name="uq_app_artifact_version"
        ),
    )

    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    artifact_type: Mapped[str] = mapped_column(String(32), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source_references: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    object_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    approval_status: Mapped[str] = mapped_column(
        String(32), default="draft", nullable=False
    )  # draft | approved | superseded
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ApplicationActivity(Base, UUIDPrimaryKeyMixin):
    """Chronological activity timeline for an application."""

    __tablename__ = "application_activities"

    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    activity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    safe_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class InterviewPrepSession(Base, UUIDPrimaryKeyMixin):
    """Saved resume-based Interview Preparation session with its own immutable PDF."""

    __tablename__ = "interview_prep_sessions"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    resume_version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    resume_reference: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(32), default="existing", nullable=False
    )  # existing | external_upload
    resume_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    study_focus: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    question_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    pdf_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class InterviewQuestion(Base, UUIDPrimaryKeyMixin):
    """Personalized interview preparation question."""

    __tablename__ = "interview_questions"

    application_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="CASCADE"), index=True, nullable=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    topic: Mapped[str] = mapped_column(String(160), default="General", nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    answer_framework: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_practiced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_saved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class InterviewSession(Base, UUIDPrimaryKeyMixin):
    """Mock interview practice session."""

    __tablename__ = "interview_sessions"

    application_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="CASCADE"), index=True, nullable=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    mode: Mapped[str] = mapped_column(String(16), default="text", nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="mixed", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="in_progress", nullable=False)
    overall_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InterviewAnswer(Base, UUIDPrimaryKeyMixin):
    """Individual mock interview Q&A turn and rubric evaluation."""

    __tablename__ = "interview_answers"

    session_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    question_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("interview_questions.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    user_answer_text: Mapped[str] = mapped_column(Text, nullable=False)
    rubric_scores: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    feedback_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class LearningPlan(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User-approved skill development plan."""

    __tablename__ = "learning_plans"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class LearningItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Individual skill gap milestone inside a learning plan."""

    __tablename__ = "learning_items"

    plan_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("learning_plans.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    target_skill: Mapped[str] = mapped_column(String(160), nullable=False)
    gap_type: Mapped[str] = mapped_column(
        String(32), default="genuine_gap", nullable=False
    )  # missing_evidence | genuine_gap
    milestones: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
