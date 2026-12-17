"""Immutable Resume Vault service and private file storage abstraction."""

import hashlib
import json
import logging
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.permissions import assert_record_ownership
from app.models.application import JobApplication
from app.models.career import CareerProfile, ResumeDocument, ResumeVersion, UploadedFile
from app.models.rag import DocumentChunk
from app.models.user import AuditLog
from app.services.profile_extraction_service import sync_resume_to_career_profile
from app.services.rag_indexing_service import index_resume_version
from app.services.storage_service import ObjectStorageService
from app.tools.document_parser import DocumentValidationError, validate_and_parse_document


def _canonical_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def upload_resume_version(
    db: Session,
    user_id: UUID,
    filename: str,
    mime_type: str,
    raw_bytes: bytes,
    label: str | None = None,
    document_id: UUID | None = None,
    set_as_default: bool = True,
) -> ResumeVersion:
    """Validate, store privately, parse, and create an immutable ResumeVersion."""
    try:
        parsed = validate_and_parse_document(raw_bytes, filename)
    except DocumentValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    object_key = f"users/{user_id}/resumes/{uuid4()}.{parsed.file_type}"
    ObjectStorageService().put_private_bytes(object_key, raw_bytes, mime_type)

    uploaded = UploadedFile(
        user_id=user_id,
        original_filename=Path(filename).name[:255],
        mime_type=mime_type[:128],
        file_size_bytes=len(raw_bytes),
        sha256_hash=parsed.sha256_hash,
        object_storage_key=object_key,
        scan_status="clean",
        purpose="resume",
    )
    db.add(uploaded)
    db.flush()

    if document_id is None:
        # Enforce maximum of 4 Master Resumes per user
        master_doc_count = db.scalar(
            select(func.count(func.distinct(ResumeVersion.document_id))).where(
                ResumeVersion.user_id == user_id,
                ResumeVersion.version_type.in_(("original", "user_updated")),
            )
        )
        if (master_doc_count or 0) >= 4:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Maximum of 4 Master Resumes allowed. "
                    "Please replace or delete an existing Master Resume."
                ),
            )
        doc = ResumeDocument(
            user_id=user_id,
            label=(label or Path(filename).stem)[:200],
        )
        db.add(doc)
        db.flush()
        next_version_number = 1
        version_type = "original"
    else:
        doc = db.scalar(select(ResumeDocument).where(ResumeDocument.id == document_id))
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
        assert_record_ownership(doc.user_id, user_id)
        max_ver = db.scalar(
            select(func.max(ResumeVersion.version_number)).where(
                ResumeVersion.document_id == doc.id
            )
        )
        next_version_number = (max_ver or 0) + 1
        version_type = "user_updated"

    extracted_payload = {
        "raw_text": parsed.text,
        "file_type": parsed.file_type,
        "page_count": parsed.page_count,
        "warnings": parsed.warnings,
    }
    base_name = (label or Path(filename).stem).strip()[:110] or "Master Resume"
    existing_names = {
        v.display_name
        for v in db.scalars(select(ResumeVersion).where(ResumeVersion.user_id == user_id))
    }
    unique_name = base_name
    suffix = 2
    while unique_name in existing_names:
        unique_name = f"{base_name} ({suffix})"[:120]
        suffix += 1

    version = ResumeVersion(
        document_id=doc.id,
        user_id=user_id,
        version_number=next_version_number,
        version_type=version_type,
        uploaded_file_id=uploaded.id,
        object_storage_key=object_key,
        extracted_content=extracted_payload,
        content_hash=_canonical_hash(extracted_payload),
        generation_metadata={
            "source": "user_upload",
            "display_name": unique_name,
        },
    )
    db.add(version)
    db.flush()

    if set_as_default:
        profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
        if profile is not None:
            profile.default_resume_version_id = version.id

    db.add(
        AuditLog(
            user_id=user_id,
            action="resume_upload",
            resource_type="resume_version",
            resource_id=str(version.id),
            safe_metadata={"version_number": next_version_number, "file_type": parsed.file_type},
        )
    )
    db.commit()
    db.refresh(version)
    try:
        index_resume_version(db, version)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Deferred RAG indexing for resume %s: %s", version.id, exc
        )
    try:
        sync_resume_to_career_profile(db, user_id, version, parsed.text)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Deferred profile sync for resume %s: %s", version.id, exc
        )
    return version


def list_resume_versions(db: Session, user_id: UUID) -> list[ResumeVersion]:
    """List all immutable resume versions owned by the user, newest first."""
    return list(
        db.scalars(
            select(ResumeVersion)
            .where(ResumeVersion.user_id == user_id)
            .order_by(ResumeVersion.created_at.desc())
        )
    )


def get_resume_version(db: Session, user_id: UUID, version_id: UUID) -> ResumeVersion:
    """Fetch a single resume version enforcing user ownership."""
    version = db.scalar(select(ResumeVersion).where(ResumeVersion.id == version_id))
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Resume version not found."
        )
    assert_record_ownership(version.user_id, user_id)
    return version


def get_resume_display_names(db: Session, user_id: UUID) -> dict[str, str]:
    """Return user's custom resume display names stored on their mutable CareerProfile."""
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    if profile is None or not isinstance(profile.preferences, dict):
        return {}
    raw = profile.preferences.get("resume_names")
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v.strip()}


def rename_resume_version(
    db: Session, user_id: UUID, version_id: UUID, display_name: str
) -> tuple[ResumeVersion, str]:
    """Store a user-friendly display_name on CareerProfile; resume_versions stays immutable."""
    version = get_resume_version(db, user_id, version_id)
    cleaned = display_name.strip()[:120]
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Resume name cannot be empty.",
        )
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    if profile is None:
        profile = CareerProfile(user_id=user_id, display_name="Candidate")
        db.add(profile)
        db.flush()
    prefs = dict(profile.preferences or {})
    names = dict(prefs.get("resume_names") or {})
    names[str(version.id)] = cleaned
    prefs["resume_names"] = names
    profile.preferences = prefs
    db.commit()
    return version, cleaned


def delete_resume_version(
    db: Session,
    user_id: UUID,
    version_id: UUID,
    cascade_tailored: bool | None = None,
) -> dict[str, object]:
    """Delete a tailored or master resume with explicit archive-vs-cascade handling."""
    version = get_resume_version(db, user_id, version_id)
    is_master = version.version_type in ("original", "user_updated")

    associated_tailored: list[ResumeVersion] = []
    if is_master:
        associated_tailored = list(
            db.scalars(
                select(ResumeVersion).where(
                    ResumeVersion.user_id == user_id,
                    ResumeVersion.version_type == "job_specific",
                    (ResumeVersion.source_resume_version_id == version.id)
                    | (ResumeVersion.document_id == version.document_id),
                )
            )
        )
        if associated_tailored and cascade_tailored is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": (
                        "This Master Resume has associated tailored resumes. "
                        "Choose whether to delete them or preserve them as archived documents."
                    ),
                    "associated_tailored_count": len(associated_tailored),
                },
            )

    storage = ObjectStorageService()
    deleted_ids: list[UUID] = [version.id]
    archived_ids: list[str] = []

    if is_master and associated_tailored:
        if cascade_tailored:
            deleted_ids.extend(t.id for t in associated_tailored)
        else:
            archived_ids = [str(t.id) for t in associated_tailored]

    # Clear CareerProfile default pointer or record archived tailored IDs
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    if profile is not None:
        if profile.default_resume_version_id in deleted_ids:
            profile.default_resume_version_id = None
        if archived_ids:
            prefs = dict(profile.preferences or {})
            archived_set = set(prefs.get("archived_resumes") or [])
            archived_set.update(archived_ids)
            prefs["archived_resumes"] = sorted(archived_set)
            profile.preferences = prefs

    # Null out JobApplication references if needed (SQLite / FK safety)
    for app_rec in db.scalars(
        select(JobApplication).where(
            JobApplication.user_id == user_id,
            (JobApplication.selected_resume_version_id.in_(deleted_ids))
            | (JobApplication.approved_resume_version_id.in_(deleted_ids)),
        )
    ):
        if app_rec.selected_resume_version_id in deleted_ids:
            app_rec.selected_resume_version_id = None
        if app_rec.approved_resume_version_id in deleted_ids:
            app_rec.approved_resume_version_id = None

    # Clean up RAG chunks and storage objects for deleted versions
    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.user_id == user_id,
            DocumentChunk.version_id.in_(deleted_ids),
        )
    )

    versions_to_delete = list(
        db.scalars(
            select(ResumeVersion).where(
                ResumeVersion.user_id == user_id,
                ResumeVersion.id.in_(deleted_ids),
            )
        )
    )
    doc_ids_to_check = {v.document_id for v in versions_to_delete}
    for v in versions_to_delete:
        if v.object_storage_key:
            try:
                storage.delete_private_object(v.object_storage_key)
            except Exception as exc:
                logging.getLogger(__name__).warning("Storage delete failed: %s", exc)
        db.delete(v)

    db.flush()

    # Delete parent ResumeDocument only if no versions remain
    for doc_id in doc_ids_to_check:
        remaining = db.scalar(
            select(func.count(ResumeVersion.id)).where(ResumeVersion.document_id == doc_id)
        )
        if not remaining:
            doc = db.scalar(select(ResumeDocument).where(ResumeDocument.id == doc_id))
            if doc is not None:
                db.delete(doc)

    db.add(
        AuditLog(
            user_id=user_id,
            action="resume_delete",
            resource_type="resume_version",
            resource_id=str(version_id),
            safe_metadata={
                "deleted_count": len(deleted_ids),
                "archived_count": len(archived_ids),
            },
        )
    )
    db.commit()
    return {
        "deleted_count": len(deleted_ids),
        "archived_count": len(archived_ids),
        "archived_ids": archived_ids,
    }
