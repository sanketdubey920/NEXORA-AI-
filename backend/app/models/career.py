"""Career profile, provenance facts, uploaded files, and immutable resume version models."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UploadedFile(Base, UUIDPrimaryKeyMixin):
    """Private file upload record stored in S3-compatible object storage."""

    __tablename__ = "uploaded_files"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    object_storage_key: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    scan_status: Mapped[str] = mapped_column(
        String(32), default="clean", nullable=False
    )  # pending | clean | rejected
    purpose: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # resume | job_description | chat_attachment
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ResumeDocument(Base, UUIDPrimaryKeyMixin):
    """Logical resume family grouping immutable resume versions."""

    __tablename__ = "resume_documents"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ResumeVersion(Base, UUIDPrimaryKeyMixin):
    """Strictly immutable, append-only resume version."""

    __tablename__ = "resume_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_number", name="uq_resume_doc_version"),
    )

    document_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("resume_documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    version_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # original | user_updated | job_specific
    source_resume_version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    application_id: Mapped[UUID | None] = mapped_column(Uuid, index=True, nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    role_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    uploaded_file_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True
    )
    object_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    extracted_content: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    generation_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )

    @property
    def display_name(self) -> str:
        """Human-friendly editable name for this resume without exposing version numbers."""
        meta = self.generation_metadata or {}
        custom = str(meta.get("display_name") or "").strip()
        if custom:
            return custom
        if self.company_name and self.role_title:
            return f"{self.company_name} — {self.role_title} Resume"
        if self.company_name:
            return f"{self.company_name} — Tailored Resume"
        if self.role_title:
            return self.role_title
        if self.version_type == "job_specific":
            return "Tailored Resume"
        return "Master Resume"


class CareerProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User's persistent career profile and master default resume pointer."""

    __tablename__ = "career_profiles"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    profile_name: Mapped[str] = mapped_column(String(120), default="Primary", nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_info: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    preferences: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    default_resume_version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )


class ProfileFact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Evidence-backed, provenance-tracked career fact."""

    __tablename__ = "profile_facts"

    profile_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("career_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    category: Mapped[str] = mapped_column(
        String(32), index=True, nullable=False
    )  # skill | education | project | experience | certification | achievement | link
    structured_value: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # user_entered | resume_extracted | imported
    source_resume_version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    evidence_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32), default="pending_review", nullable=False
    )  # pending_review | verified | rejected
