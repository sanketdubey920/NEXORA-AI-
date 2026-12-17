"""Company Research, Career Progress, Learning Roadmap, and LinkedIn/GitHub routes."""

import hashlib
import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.prompts.advanced_agents import (
    COMPANY_RESEARCH_PROMPT,
    LINKEDIN_GITHUB_PROMPT,
    CompanyResearchReport,
    ProfileImprovementOutput,
)
from app.ai.providers import get_chat_model
from app.api.deps import get_current_user
from app.core.permissions import assert_record_ownership
from app.db.session import get_db
from app.models.application import (
    ApplicationActivity,
    GeneratedArtifact,
    JobApplication,
    JobDescription,
)
from app.models.user import User
from app.services.career_progress_service import (
    compute_career_progress_metrics,
    generate_and_save_learning_roadmap,
    get_active_learning_plans,
    get_user_career_evidence_summary,
    update_learning_item_progress,
)
from app.tools.safe_web import (
    SSRFBlockedError,
    safe_fetch_page_text,
    search_company_sources,
)

router = APIRouter(tags=["research_and_career"])


class CompanyResearchRequest(BaseModel):
    company_url: str | None = Field(default=None, max_length=500)


class StandaloneCompanyResearchRequest(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=200)
    role_title: str = Field(default="", max_length=200)
    company_url: str | None = Field(default=None, max_length=500)


@router.post("/research/company")
def standalone_company_research(
    payload: StandaloneCompanyResearchRequest,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict[str, Any]:
    """Run standalone SSRF-safe Company & optional Role Research without requiring a JD."""
    sources_payload: list[dict[str, Any]] = []
    if payload.company_url:
        try:
            fetched = safe_fetch_page_text(payload.company_url)
            sources_payload.append(
                {
                    "title": fetched.title,
                    "url": fetched.url,
                    "published_date": None,
                    "retrieved_at": fetched.retrieved_at,
                    "excerpt": fetched.text_excerpt,
                }
            )
        except SSRFBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Blocked unsafe URL: {exc}",
            ) from exc
        except Exception as exc:
            sources_payload.append(
                {
                    "title": payload.company_url,
                    "url": payload.company_url,
                    "retrieved_at": "",
                    "excerpt": f"Source unavailable: {type(exc).__name__}",
                }
            )

    for hit in search_company_sources(payload.company_name, payload.role_title or ""):
        sources_payload.append(
            {
                "title": hit.title,
                "url": hit.url,
                "published_date": hit.published_date,
                "retrieved_at": hit.retrieved_at,
                "excerpt": hit.snippet,
            }
        )

    llm = get_chat_model(tier="reasoning").with_structured_output(CompanyResearchReport)
    report: CompanyResearchReport = (COMPANY_RESEARCH_PROMPT | llm).invoke(
        {
            "company_name": payload.company_name.strip(),
            "role_title": payload.role_title.strip() or "General Engineering / Product",
            "jd_text": "No JD provided; general company & role research.",
            "sources_json": json.dumps(sources_payload),
        }
    )
    return report.model_dump()


class LearningItemUpdateRequest(BaseModel):
    is_completed: bool


class ProfileImprovementRequest(BaseModel):
    target_role: str = Field(default="Software Engineer", max_length=200)
    profile_url: str | None = Field(default=None, max_length=500)
    pasted_profile_text: str = Field(default="", max_length=10000)


@router.post("/applications/{application_id}/research")
def research_company(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    payload: CompanyResearchRequest | None = None,
) -> dict[str, Any]:
    """Run SSRF-safe Company Research and save a dated, cited snapshot to the application."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, current_user.id)

    jd = db.scalar(select(JobDescription).where(JobDescription.application_id == application_id))
    sources_payload: list[dict[str, Any]] = []

    if payload and payload.company_url:
        try:
            fetched = safe_fetch_page_text(payload.company_url)
            sources_payload.append(
                {
                    "title": fetched.title,
                    "url": fetched.url,
                    "published_date": None,
                    "retrieved_at": fetched.retrieved_at,
                    "excerpt": fetched.text_excerpt,
                }
            )
        except SSRFBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Blocked unsafe URL: {exc}",
            ) from exc
        except Exception as exc:
            sources_payload.append(
                {
                    "title": payload.company_url,
                    "url": payload.company_url,
                    "retrieved_at": "",
                    "excerpt": f"Source unavailable: {type(exc).__name__}",
                }
            )

    for item in search_company_sources(app_record.company_name, app_record.role_title):
        sources_payload.append(
            {
                "title": item.title,
                "url": item.url,
                "published_date": item.published_date,
                "retrieved_at": item.retrieved_at,
                "excerpt": item.snippet,
            }
        )

    llm = get_chat_model(tier="reasoning").with_structured_output(CompanyResearchReport)
    report: CompanyResearchReport = (COMPANY_RESEARCH_PROMPT | llm).invoke(
        {
            "company_name": app_record.company_name,
            "role_title": app_record.role_title,
            "jd_text": jd.original_text[:2500] if jd else "",
            "sources_json": json.dumps(sources_payload, ensure_ascii=False),
        }
    )

    report_dict = report.model_dump()
    encoded = json.dumps(report_dict, sort_keys=True).encode("utf-8")
    artifact = GeneratedArtifact(
        application_id=application_id,
        user_id=current_user.id,
        artifact_type="company_research",
        version_number=1,
        source_references={"urls": [s["url"] for s in sources_payload if s.get("url")]},
        content=report_dict,
        content_hash=hashlib.sha256(encoded).hexdigest(),
        approval_status="approved",
    )
    db.add(artifact)
    db.add(
        ApplicationActivity(
            application_id=application_id,
            user_id=current_user.id,
            activity_type="company_research_saved",
            safe_metadata={"source_count": len(sources_payload)},
        )
    )
    db.commit()
    return report_dict


@router.get("/career/progress")
def get_career_progress(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Return deterministic skill classification, recurring JD gaps, and learning plans."""
    return {
        "metrics": compute_career_progress_metrics(db, current_user.id),
        "learning_plans": get_active_learning_plans(db, current_user.id),
    }


@router.post("/career/learning-plans", status_code=status.HTTP_201_CREATED)
def create_learning_roadmap(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate and save a personalized learning roadmap from deterministic gaps."""
    return generate_and_save_learning_roadmap(db, current_user.id)


@router.patch("/career/learning-items/{item_id}")
def toggle_learning_item(
    item_id: UUID,
    payload: LearningItemUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Update learning progress on a roadmap milestone."""
    updated = update_learning_item_progress(db, current_user.id, item_id, payload.is_completed)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Learning item not found."
        )
    return updated


@router.post("/career/profile-improvements")
def suggest_profile_improvements(
    payload: ProfileImprovementRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate copy-ready LinkedIn & GitHub improvements grounded in verified user evidence."""
    fetched_text = ""
    if payload.profile_url:
        try:
            fetched = safe_fetch_page_text(payload.profile_url)
            fetched_text = f"\nPublic URL ({fetched.url}):\n{fetched.text_excerpt}"
        except SSRFBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Blocked unsafe URL: {exc}",
            ) from exc
        except Exception:
            fetched_text = f"\nPublic URL ({payload.profile_url}) could not be fetched."

    evidence = get_user_career_evidence_summary(db, current_user.id)
    llm = get_chat_model(tier="reasoning").with_structured_output(ProfileImprovementOutput)
    result: ProfileImprovementOutput = (LINKEDIN_GITHUB_PROMPT | llm).invoke(
        {
            "target_role": payload.target_role,
            "profile_input": (payload.pasted_profile_text + fetched_text).strip() or "None",
            "evidence_json": json.dumps(evidence, ensure_ascii=False),
        }
    )
    return result.model_dump()
