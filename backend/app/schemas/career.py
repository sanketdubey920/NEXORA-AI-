"""Career profile, profile facts, and immutable resume version schemas."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ResumeVersionResponse(BaseModel):
    """Immutable resume version metadata and extracted content."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    version_number: int
    version_type: str
    source_resume_version_id: UUID | None = None
    application_id: UUID | None = None
    company_name: str | None = None
    role_title: str | None = None
    display_name: str = "Master Resume"
    extracted_content: dict[str, Any]
    content_hash: str
    created_at: datetime


class ResumeRenameRequest(BaseModel):
    """Editable display name for a resume in the library."""

    display_name: str = Field(..., min_length=1, max_length=120)


class ProfileFactCreate(BaseModel):
    """Create or update a user-entered/verified profile fact."""

    category: Literal[
        "skill",
        "education",
        "project",
        "experience",
        "certification",
        "achievement",
        "link",
    ]
    structured_value: dict[str, Any]
    evidence_reference: str | None = None
    verification_status: Literal["pending_review", "verified", "rejected"] = "verified"


class ProfileFactResponse(BaseModel):
    """Evidence-backed career fact."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    profile_id: UUID
    category: str
    structured_value: dict[str, Any]
    source_type: str
    source_resume_version_id: UUID | None = None
    evidence_reference: str | None = None
    verification_status: str
    created_at: datetime


class ProfileFactUpdate(BaseModel):
    """Update an existing profile fact's value or verification status."""

    structured_value: dict[str, Any] | None = None
    evidence_reference: str | None = None
    verification_status: Literal["pending_review", "extracted", "verified", "rejected"] | None = None


class ConflictResolutionRequest(BaseModel):
    """Resolve a detected conflict between Master Resumes."""

    conflict_id: str
    resolution: Literal["keep_existing", "use_incoming", "dismiss"]


class CareerProfileUpdate(BaseModel):
    """Editable career profile fields."""

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_info: dict[str, Any] | None = None
    summary: str | None = None
    preferences: dict[str, Any] | None = None
    default_resume_version_id: UUID | None = None


class CareerProfileResponse(BaseModel):
    """Full career profile with verified facts."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    profile_name: str
    display_name: str
    contact_info: dict[str, Any] = Field(default_factory=dict)
    summary: str
    preferences: dict[str, Any]
    default_resume_version_id: UUID | None = None
    facts: list[ProfileFactResponse] = Field(default_factory=list)
