"""Career Profile and provenance-backed ProfileFact API routes."""

from typing import Annotated

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.permissions import assert_record_ownership
from app.db.session import get_db
from app.models.career import CareerProfile, ProfileFact, ResumeVersion
from app.models.user import User
from app.schemas.career import (
    CareerProfileResponse,
    CareerProfileUpdate,
    ConflictResolutionRequest,
    ProfileFactCreate,
    ProfileFactResponse,
    ProfileFactUpdate,
)
from app.services.rag_indexing_service import index_profile_facts

router = APIRouter(prefix="/profile", tags=["profile"])


def _get_or_create_profile(db: Session, user: User) -> CareerProfile:
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user.id))
    if profile is None:
        profile = CareerProfile(
            user_id=user.id,
            profile_name="Primary",
            display_name=user.full_name,
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.get("", response_model=CareerProfileResponse)
def get_profile(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Fetch the user's career profile and all provenance-tracked facts."""
    profile = _get_or_create_profile(db, current_user)
    facts = list(
        db.scalars(
            select(ProfileFact)
            .where(ProfileFact.profile_id == profile.id, ProfileFact.user_id == current_user.id)
            .order_by(ProfileFact.created_at.asc())
        )
    )
    return CareerProfileResponse(
        id=profile.id,
        profile_name=profile.profile_name,
        display_name=profile.display_name,
        contact_info=profile.contact_info or {},
        summary=profile.summary,
        preferences=profile.preferences,
        default_resume_version_id=profile.default_resume_version_id,
        facts=[ProfileFactResponse.model_validate(f) for f in facts],
    )


@router.patch("", response_model=CareerProfileResponse)
def update_profile(
    payload: CareerProfileUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Update editable career profile fields or default master resume pointer."""
    profile = _get_or_create_profile(db, current_user)
    if payload.display_name is not None:
        profile.display_name = payload.display_name.strip()
    if payload.contact_info is not None:
        profile.contact_info = payload.contact_info
    if payload.summary is not None:
        profile.summary = payload.summary
    if payload.preferences is not None:
        merged_prefs = dict(profile.preferences or {})
        merged_prefs.update(payload.preferences)
        profile.preferences = merged_prefs
    if payload.default_resume_version_id is not None:
        ver = db.scalar(
            select(ResumeVersion).where(ResumeVersion.id == payload.default_resume_version_id)
        )
        if ver is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Resume version not found."
            )
        assert_record_ownership(ver.user_id, current_user.id)
        profile.default_resume_version_id = ver.id

    db.commit()
    db.refresh(profile)
    return get_profile(current_user=current_user, db=db)


@router.post("/facts", response_model=ProfileFactResponse, status_code=status.HTTP_201_CREATED)
def add_profile_fact(
    payload: ProfileFactCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Add a user-entered verified career fact to the profile."""
    profile = _get_or_create_profile(db, current_user)
    fact = ProfileFact(
        profile_id=profile.id,
        user_id=current_user.id,
        category=payload.category,
        structured_value=payload.structured_value,
        source_type="user_entered",
        evidence_reference=payload.evidence_reference,
        verification_status=payload.verification_status,
    )
    db.add(fact)
    db.commit()
    db.refresh(fact)
    index_profile_facts(db, profile, [fact])
    return ProfileFactResponse.model_validate(fact)


@router.patch("/facts/{fact_id}", response_model=ProfileFactResponse)
def update_profile_fact(
    fact_id: UUID,
    payload: ProfileFactUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Edit or verify an existing profile fact."""
    fact = db.scalar(select(ProfileFact).where(ProfileFact.id == fact_id))
    if fact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile fact not found.")
    assert_record_ownership(fact.user_id, current_user.id)

    if payload.structured_value is not None:
        fact.structured_value = payload.structured_value
    if payload.evidence_reference is not None:
        fact.evidence_reference = payload.evidence_reference
    if payload.verification_status is not None:
        fact.verification_status = payload.verification_status
    db.commit()
    db.refresh(fact)
    return ProfileFactResponse.model_validate(fact)


@router.delete("/facts/{fact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile_fact(
    fact_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a profile fact owned by the user."""
    fact = db.scalar(select(ProfileFact).where(ProfileFact.id == fact_id))
    if fact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile fact not found.")
    assert_record_ownership(fact.user_id, current_user.id)
    db.delete(fact)
    db.commit()


@router.post("/conflicts/resolve")
def resolve_profile_conflict(
    payload: ConflictResolutionRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Resolve a detected conflict between multiple Master Resumes."""
    profile = _get_or_create_profile(db, current_user)
    prefs = dict(profile.preferences or {})
    conflicts = list(prefs.get("pending_conflicts") or [])
    target = next((c for c in conflicts if c.get("id") == payload.conflict_id), None)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conflict not found.")

    if payload.resolution == "use_incoming" and target.get("existing_fact_id"):
        existing_fact = db.scalar(
            select(ProfileFact).where(
                ProfileFact.id == UUID(target["existing_fact_id"]),
                ProfileFact.user_id == current_user.id,
            )
        )
        if existing_fact is not None:
            existing_fact.structured_value = {"text": target.get("incoming_value", "")}
            existing_fact.verification_status = "verified"

    prefs["pending_conflicts"] = [c for c in conflicts if c.get("id") != payload.conflict_id]
    profile.preferences = prefs
    db.commit()
    return {"resolved": True, "remaining_conflicts": len(prefs["pending_conflicts"])}
