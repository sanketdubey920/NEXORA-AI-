"""Immutable Resume Vault API routes."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.session import get_db
from app.models.career import ResumeVersion
from app.models.user import User
from app.schemas.career import ResumeRenameRequest, ResumeVersionResponse
from app.services.ats_readiness_engine import evaluate_ats_readiness
from app.services.resume_service import (
    delete_resume_version,
    get_resume_display_names,
    get_resume_version,
    list_resume_versions,
    rename_resume_version,
    upload_resume_version,
)
from app.tools.document_parser import DocumentValidationError, validate_and_parse_document
from app.services.storage_service import ObjectStorageService
from app.tools.document_exporter import (
    build_resume_filename_stem,
    export_resume_to_docx,
    export_resume_to_pdf,
    extract_full_export_sections,
    extract_master_format_profile,
    preserve_docx_formatting,
)

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.post("", response_model=ResumeVersionResponse, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
    label: Annotated[str | None, Form()] = None,
    document_id: Annotated[UUID | None, Form()] = None,
    set_as_default: Annotated[bool, Form()] = True,
):
    """Upload a PDF or DOCX resume and create a new immutable ResumeVersion."""
    max_bytes = get_settings().max_upload_size_bytes
    chunks: list[bytes] = []
    total_read = 0
    while chunk := await file.read(64 * 1024):
        total_read += len(chunk)
        if total_read > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            )
        chunks.append(chunk)
    raw_bytes = b"".join(chunks)
    version = upload_resume_version(
        db=db,
        user_id=current_user.id,
        filename=file.filename or "resume.pdf",
        mime_type=file.content_type or "application/octet-stream",
        raw_bytes=raw_bytes,
        label=label,
        document_id=document_id,
        set_as_default=set_as_default,
    )
    return ResumeVersionResponse.model_validate(version)


def _serialize_resume(version, custom_names: dict[str, str]) -> ResumeVersionResponse:
    res = ResumeVersionResponse.model_validate(version)
    override = custom_names.get(str(version.id))
    if override:
        res.display_name = override
    return res


@router.get("", response_model=list[ResumeVersionResponse])
def list_resumes(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """List all immutable resume versions owned by the authenticated user."""
    versions = list_resume_versions(db, current_user.id)
    names = get_resume_display_names(db, current_user.id)
    return [_serialize_resume(v, names) for v in versions]


@router.get("/paginated")
def list_resumes_paginated(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=120)] = None,
    version_type: Annotated[Literal["all", "master", "tailored"], Query()] = "all",
    archived: Annotated[Literal["false", "true", "all"], Query()] = "false",
    sort: Annotated[Literal["newest", "oldest", "company"], Query()] = "newest",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Scalable paginated, searchable, filterable Resume Library endpoint (supports 1000+ resumes)."""
    from sqlalchemy import select as sa_select

    from app.models.career import CareerProfile

    versions = list_resume_versions(db, current_user.id)
    names = get_resume_display_names(db, current_user.id)
    profile = db.scalar(sa_select(CareerProfile).where(CareerProfile.user_id == current_user.id))
    archived_ids = set((profile.preferences or {}).get("archived_resumes", [])) if profile else set()

    serialized = []
    master_count = 0
    tailored_count = 0
    for v in versions:
        is_tailored = v.version_type == "job_specific"
        if is_tailored:
            tailored_count += 1
        else:
            master_count += 1
        item = _serialize_resume(v, names).model_dump(mode="json")
        item["is_archived"] = str(v.id) in archived_ids
        serialized.append(item)

    filtered = serialized
    if version_type == "master":
        filtered = [x for x in filtered if x["version_type"] != "job_specific"]
    elif version_type == "tailored":
        filtered = [x for x in filtered if x["version_type"] == "job_specific"]

    if archived == "false":
        filtered = [x for x in filtered if not x["is_archived"]]
    elif archived == "true":
        filtered = [x for x in filtered if x["is_archived"]]

    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            x
            for x in filtered
            if needle in (x.get("display_name") or "").lower()
            or needle in (x.get("company_name") or "").lower()
            or needle in (x.get("role_title") or "").lower()
        ]

    if sort == "oldest":
        filtered.sort(key=lambda x: x["created_at"])
    elif sort == "company":
        filtered.sort(key=lambda x: (x.get("company_name") or "zzz").lower())
    else:
        filtered.sort(key=lambda x: x["created_at"], reverse=True)

    total = len(filtered)
    page_items = filtered[offset : offset + limit]
    return {
        "items": page_items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "master_count": master_count,
        "tailored_count": tailored_count,
    }


@router.get("/{version_id}", response_model=ResumeVersionResponse)
def get_resume(
    version_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Retrieve a single immutable resume version."""
    version = get_resume_version(db, current_user.id, version_id)
    names = get_resume_display_names(db, current_user.id)
    return _serialize_resume(version, names)


@router.patch("/{version_id}", response_model=ResumeVersionResponse)
def rename_resume(
    version_id: UUID,
    payload: ResumeRenameRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Rename a resume's user-friendly display label without altering its immutable content."""
    version, cleaned = rename_resume_version(db, current_user.id, version_id, payload.display_name)
    res = ResumeVersionResponse.model_validate(version)
    res.display_name = cleaned
    return res


@router.get("/{version_id}/export")
def export_resume(
    version_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[Literal["docx", "pdf"], Query()] = "pdf",
    inline: Annotated[bool, Query()] = False,
):
    """Export an immutable resume version to clean, ATS-readable PDF or DOCX."""
    version = get_resume_version(db, current_user.id, version_id)
    title = (
        f"{current_user.full_name} — {version.role_title or 'Resume'}"
        if version.company_name is None
        else f"{current_user.full_name} — {version.role_title} ({version.company_name})"
    )
    sections = extract_full_export_sections(version.extracted_content)

    storage = ObjectStorageService()
    format_profile: dict[str, Any] | None = None
    source_docx_bytes: bytes | None = None
    src_ver = (
        db.scalar(
            select(ResumeVersion).where(ResumeVersion.id == version.source_resume_version_id)
        )
        if version.source_resume_version_id
        else None
    )
    ref_ver = src_ver or version
    if ref_ver.object_storage_key:
        try:
            src_bytes = storage.get_private_bytes(ref_ver.object_storage_key)
            src_ft = str(ref_ver.extracted_content.get("file_type", "")).lower()
            if src_ft in {"docx", "pdf"}:
                format_profile = extract_master_format_profile(src_bytes, src_ft)
            if src_ft == "docx":
                source_docx_bytes = src_bytes
        except Exception:
            format_profile = None
            source_docx_bytes = None

    if format == "docx":
        data_docx: bytes | None = None
        if version.version_type == "job_specific":
            try:
                data_docx = storage.get_private_bytes(
                    f"users/{current_user.id}/tailored/{version.id}.docx"
                )
            except Exception:
                data_docx = None
        if data_docx is None and source_docx_bytes is not None:
            data_docx = preserve_docx_formatting(
                source_docx_bytes,
                sections["summary"],
                sections["skills"],
                sections["experience_bullets"],
                sections["project_bullets"],
                skill_categories=sections["skill_categories"],
            )
        if data_docx is None:
            data_docx = export_resume_to_docx(
                title,
                sections["summary"],
                sections["skills"],
                sections["experience_bullets"],
                sections["project_bullets"],
                candidate_header=sections["candidate_header"],
                skill_categories=sections["skill_categories"],
                education_certifications=sections["education_certifications"],
                format_profile=format_profile,
            )
        data = data_docx
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ext = "docx"
    else:
        data_pdf: bytes | None = None
        if (
            inline
            and version.version_type == "original"
            and version.object_storage_key
            and version.extracted_content.get("file_type") == "pdf"
        ):
            try:
                data_pdf = storage.get_private_bytes(version.object_storage_key)
            except Exception:
                data_pdf = None
        elif version.version_type == "job_specific" and version.object_storage_key:
            try:
                data_pdf = storage.get_private_bytes(version.object_storage_key)
            except Exception:
                data_pdf = None
        if data_pdf is None:
            data_pdf = export_resume_to_pdf(
                title,
                sections["summary"],
                sections["skills"],
                sections["experience_bullets"],
                sections["project_bullets"],
                candidate_header=sections["candidate_header"],
                skill_categories=sections["skill_categories"],
                education_certifications=sections["education_certifications"],
                format_profile=format_profile,
            )
        data = data_pdf
        media = "application/pdf"
        ext = "pdf"

    import re

    custom_names = get_resume_display_names(db, current_user.id)
    if str(version.id) in custom_names:
        raw_name = custom_names[str(version.id)]
        safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_name).strip("_") or "Resume"
    elif version.version_type == "job_specific" and (version.company_name or version.role_title):
        safe_slug = build_resume_filename_stem(
            version.company_name or "", version.role_title or ""
        )
    else:
        display_name = version.display_name
        safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", display_name).strip("_") or "Resume"
    filename = f"{safe_slug}.{ext}"
    disposition = "inline" if (inline and ext == "pdf") else "attachment"
    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


@router.get("/{version_id}/download-url")
def get_presigned_download_url(
    version_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Return a short-lived private S3/R2 presigned URL for the uploaded original resume."""
    version = get_resume_version(db, current_user.id, version_id)
    if not version.object_storage_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No original binary stored for this resume version.",
        )
    storage = ObjectStorageService()
    if storage.uses_s3:
        url = storage.generate_presigned_download_url(
            version.object_storage_key, expires_in_seconds=300
        )
        return {"url": url, "expires_in_seconds": 300, "storage": "s3_presigned"}
    return {
        "url": f"/api/v1/resumes/{version_id}/export?format=pdf",
        "expires_in_seconds": 300,
        "storage": "server_authenticated",
    }


@router.post("/{version_id}/archive")
def toggle_archive_resume(
    version_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    archived: Annotated[bool, Query()] = True,
):
    """Archive or unarchive a resume without altering its immutable content."""
    from sqlalchemy import select as sa_select

    from app.models.career import CareerProfile

    version = get_resume_version(db, current_user.id, version_id)
    profile = db.scalar(sa_select(CareerProfile).where(CareerProfile.user_id == current_user.id))
    if profile is None:
        profile = CareerProfile(user_id=current_user.id, display_name=current_user.full_name)
        db.add(profile)
        db.flush()
    prefs = dict(profile.preferences or {})
    arch = set(prefs.get("archived_resumes") or [])
    if archived:
        arch.add(str(version.id))
    else:
        arch.discard(str(version.id))
    prefs["archived_resumes"] = sorted(arch)
    profile.preferences = prefs
    db.commit()
    return {"id": str(version.id), "is_archived": archived}


@router.delete("/{version_id}")
def delete_resume(
    version_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    cascade_tailored: Annotated[bool | None, Query()] = None,
):
    """Delete a resume version. For Master Resumes with tailored children, requires explicit choice."""
    return delete_resume_version(
        db=db,
        user_id=current_user.id,
        version_id=version_id,
        cascade_tailored=cascade_tailored,
    )


@router.post("/ats-check")
async def ats_check_resume(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile | None, File()] = None,
    resume_version_id: Annotated[UUID | None, Form()] = None,
    jd_text: Annotated[str | None, Form()] = None,
):
    """Standalone ATS Resume Checker for any uploaded resume or saved ResumeVersion."""
    import re

    resume_text = ""
    warnings: list[str] = []
    source_name = "Uploaded Resume"

    if file is not None:
        max_bytes = get_settings().max_upload_size_bytes
        raw_bytes = await file.read(max_bytes + 1)
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="File exceeds maximum allowed size.",
            )
        try:
            parsed = validate_and_parse_document(raw_bytes, file.filename or "resume.pdf")
        except DocumentValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        resume_text = parsed.text
        warnings = parsed.warnings
        source_name = file.filename or "Uploaded Resume"
    elif resume_version_id is not None:
        ver = get_resume_version(db, current_user.id, resume_version_id)
        resume_text = str(ver.extracted_content.get("raw_text", ""))
        warnings = list(ver.extracted_content.get("warnings", []))
        source_name = ver.display_name
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either an uploaded resume file or resume_version_id.",
        )

    # Extract target keywords deterministically from JD if provided
    required_skills: list[str] = []
    if jd_text and jd_text.strip():
        tech_vocab = [
            "python", "java", "javascript", "typescript", "react", "next.js", "node.js",
            "fastapi", "django", "flask", "sql", "postgresql", "pgvector", "redis",
            "docker", "kubernetes", "aws", "gcp", "azure", "pytorch", "tensorflow",
            "langchain", "langgraph", "ci/cd", "git", "linux", "rest", "graphql",
            "microservices", "machine learning", "deep learning", "nlp", "llm", "rag",
        ]
        jd_lower = jd_text.lower()
        for kw in tech_vocab:
            if re.search(rf"(?<![a-z0-9_]){re.escape(kw)}(?![a-z0-9_])", jd_lower) or (
                any(c in kw for c in "+#.") and kw in jd_lower
            ):
                required_skills.append(kw)

    report = evaluate_ats_readiness(
        resume_text=resume_text,
        required_skills=required_skills,
        parser_warnings=warnings,
    )

    # Compute category-wise scores transparently
    passed_checks = sum(1 for c in report.checks if c.status == "pass")
    total_checks = max(len(report.checks), 1)
    formatting_score = round((passed_checks / total_checks) * 100)
    word_count = len(resume_text.split())
    readability_score = 90 if 250 <= word_count <= 1100 else (70 if word_count >= 120 else 45)
    keyword_score = report.keyword_coverage_pct if required_skills else formatting_score
    lower_res = resume_text.lower()
    exp_score = 90 if ("experience" in lower_res or "intern" in lower_res) else 50
    edu_score = 90 if ("education" in lower_res or "b.tech" in lower_res or "b.s" in lower_res or "degree" in lower_res or "university" in lower_res) else 55
    overall_score = round(
        formatting_score * 0.25
        + readability_score * 0.15
        + keyword_score * 0.30
        + exp_score * 0.15
        + edu_score * 0.15
    )

    return {
        "source_name": source_name,
        "has_jd": bool(jd_text and jd_text.strip()),
        "estimated_ats_score": overall_score,
        "category_scores": {
            "structure_and_formatting": formatting_score,
            "readability": readability_score,
            "keyword_alignment": keyword_score,
            "experience_relevance": exp_score,
            "education_relevance": edu_score,
        },
        "word_count": word_count,
        "keyword_coverage_pct": report.keyword_coverage_pct,
        "matched_keywords": report.matched_keywords,
        "missing_keywords": report.missing_keywords,
        "checks": [
            {
                "check_name": c.check_name,
                "status": c.status,
                "detail": c.detail,
                "recommendation": c.recommendation,
            }
            for c in report.checks
        ],
        "disclaimer": report.disclaimer,
    }
