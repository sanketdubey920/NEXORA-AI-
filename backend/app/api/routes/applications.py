"""Job Applications CRUD and activity timeline routes."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.permissions import assert_record_ownership
from app.db.session import get_db
from app.models.application import (
    Analysis,
    ApplicationActivity,
    GeneratedArtifact,
    JobApplication,
    JobDescription,
)
from app.models.career import CareerProfile, ResumeVersion
from app.models.user import User
from app.schemas.career import ResumeVersionResponse
from app.services.application_workflow_service import (
    approve_tailored_resume_workflow,
    run_application_analysis_workflow,
)
from app.services.rag_indexing_service import index_job_description

router = APIRouter(prefix="/applications", tags=["applications"])


class ApplicationCreate(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=200)
    role_title: str = Field(..., min_length=1, max_length=200)
    location: str | None = None
    jd_text: str = Field(..., min_length=10)
    selected_resume_version_id: UUID | None = None


class ApplicationUpdate(BaseModel):
    status: str | None = None
    notes: str | None = None


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_name: str
    role_title: str
    location: str | None
    status: str
    selected_resume_version_id: UUID | None
    approved_resume_version_id: UUID | None
    notes: str


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
def create_application(
    payload: ApplicationCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Create a job application snapshot pinned to an immutable resume version."""
    resume_id = payload.selected_resume_version_id
    if resume_id is None:
        profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == current_user.id))
        resume_id = profile.default_resume_version_id if profile else None

    if resume_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload or select a resume version before creating an application.",
        )

    version = db.scalar(select(ResumeVersion).where(ResumeVersion.id == resume_id))
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Resume version not found."
        )
    assert_record_ownership(version.user_id, current_user.id)

    app_record = JobApplication(
        user_id=current_user.id,
        company_name=payload.company_name.strip(),
        role_title=payload.role_title.strip(),
        location=payload.location,
        status="preparing",
        selected_resume_version_id=version.id,
    )
    db.add(app_record)
    db.flush()

    jd_row = JobDescription(
        application_id=app_record.id,
        user_id=current_user.id,
        original_text=payload.jd_text,
    )
    db.add(jd_row)
    db.add(
        ApplicationActivity(
            application_id=app_record.id,
            user_id=current_user.id,
            activity_type="application_created",
            safe_metadata={"company": app_record.company_name, "role": app_record.role_title},
        )
    )
    db.commit()
    db.refresh(app_record)
    db.refresh(jd_row)
    index_job_description(db, jd_row, app_record)
    return ApplicationResponse.model_validate(app_record)


@router.get("", response_model=list[ApplicationResponse])
def list_applications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """List all job applications owned by the user."""
    rows = list(
        db.scalars(
            select(JobApplication)
            .where(JobApplication.user_id == current_user.id)
            .order_by(JobApplication.created_at.desc())
        )
    )
    return [ApplicationResponse.model_validate(r) for r in rows]


@router.get("/{application_id}", response_model=ApplicationResponse)
def get_application(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Fetch a single job application enforcing user ownership."""
    record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(record.user_id, current_user.id)
    return ApplicationResponse.model_validate(record)


@router.patch("/{application_id}", response_model=ApplicationResponse)
def update_application(
    application_id: UUID,
    payload: ApplicationUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Update user-controlled status or notes on an application."""
    record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(record.user_id, current_user.id)

    if payload.status is not None:
        record.status = payload.status
    if payload.notes is not None:
        record.notes = payload.notes

    db.commit()
    db.refresh(record)
    return ApplicationResponse.model_validate(record)


class ApproveResumeRequest(BaseModel):
    approved: bool = True


@router.post("/{application_id}/analyze")
def analyze_application(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Run LangGraph JD Analysis, Fit Analysis, Tailored Resume Draft, Grounding & ATS checks."""
    return run_application_analysis_workflow(db, current_user.id, application_id)


@router.post("/{application_id}/approve-resume")
def approve_resume(
    application_id: UUID,
    payload: ApproveResumeRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Approve or reject the tailored resume draft; saves immutable job_specific ResumeVersion."""
    version = approve_tailored_resume_workflow(
        db, current_user.id, application_id, approved=payload.approved
    )
    if version is None:
        return {"status": "rejected", "approved_resume_version": None}
    return {
        "status": "approved",
        "approved_resume_version": ResumeVersionResponse.model_validate(version).model_dump(),
    }


@router.get("/{application_id}/details")
def get_application_details(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Fetch full application snapshot: JD analysis, fit analysis, ATS report, and artifacts."""
    record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(record.user_id, current_user.id)

    jd = db.scalar(select(JobDescription).where(JobDescription.application_id == application_id))
    analyses = list(
        db.scalars(
            select(Analysis)
            .where(Analysis.application_id == application_id, Analysis.user_id == current_user.id)
            .order_by(Analysis.created_at.desc())
        )
    )
    artifacts = list(
        db.scalars(
            select(GeneratedArtifact)
            .where(
                GeneratedArtifact.application_id == application_id,
                GeneratedArtifact.user_id == current_user.id,
            )
            .order_by(GeneratedArtifact.created_at.desc())
        )
    )

    return {
        "application": ApplicationResponse.model_validate(record).model_dump(),
        "jd_analysis": jd.normalized_requirements if jd else {},
        "analyses": [
            {"id": str(a.id), "type": a.analysis_type, "result": a.result, "evidence": a.evidence}
            for a in analyses
        ],
        "artifacts": [
            {
                "id": str(art.id),
                "type": art.artifact_type,
                "approval_status": art.approval_status,
                "content": art.content,
            }
            for art in artifacts
        ],
    }


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete an application and all associated JD, analyses, artifacts, and interview records."""
    record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(record.user_id, current_user.id)
    db.delete(record)
    db.commit()
