"""Interview Preparation, Text Mock Interview, and Supporting Documents routes."""

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.checkpointer import get_langgraph_checkpointer
from app.ai.graphs.mock_interview_graph import build_mock_interview_graph
from app.ai.prompts.interview_and_docs import (
    INTERVIEW_PACK_PROMPT,
    PRACTICE_ANSWER_EVAL_PROMPT,
    RESUME_INTERVIEW_PREP_PROMPT,
    SUPPORTING_DOCS_PROMPT,
    InterviewPackOutput,
    PracticeAnswerEvaluation,
    SupportingDocsOutput,
)
from app.ai.providers import get_chat_model
from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.permissions import assert_record_ownership
from app.db.session import get_db
from app.models.application import (
    GeneratedArtifact,
    InterviewAnswer,
    InterviewPrepSession,
    InterviewQuestion,
    InterviewSession,
    JobApplication,
    JobDescription,
)
from app.models.career import CareerProfile, ProfileFact, ResumeVersion
from app.models.user import ConsentRecord, User
from app.services.storage_service import ObjectStorageService
from app.tools.document_exporter import export_interview_prep_to_pdf
from app.tools.document_parser import DocumentValidationError, validate_and_parse_document


def _ensure_prep_sessions_table(db: Session) -> None:
    try:
        InterviewPrepSession.__table__.create(bind=db.get_bind(), checkfirst=True)
    except Exception:
        pass


def _load_career_profile_context(db: Session, user_id: UUID) -> dict[str, Any]:
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    facts = list(
        db.scalars(
            select(ProfileFact)
            .where(
                ProfileFact.user_id == user_id,
                ProfileFact.verification_status != "rejected",
            )
            .limit(40)
        )
    )
    return {
        "display_name": profile.display_name if profile else "",
        "summary": profile.summary if profile else "",
        "preferences": profile.preferences if profile else {},
        "facts": [
            {
                "category": f.category,
                "verification_status": f.verification_status,
                "value": f.structured_value,
            }
            for f in facts
        ],
    }


def _load_company_research_context(db: Session, application_id: UUID | None) -> dict[str, Any]:
    if application_id is None:
        return {}
    art = db.scalar(
        select(GeneratedArtifact)
        .where(
            GeneratedArtifact.application_id == application_id,
            GeneratedArtifact.artifact_type == "company_research",
        )
        .order_by(GeneratedArtifact.version_number.desc())
    )
    return art.content if art and isinstance(art.content, dict) else {}

router = APIRouter(tags=["interviews"])


def _get_mock_checkpointer():
    return get_langgraph_checkpointer()


class StartMockInterviewRequest(BaseModel):
    mode: Literal["text", "voice"] = "text"


class MockAnswerRequest(BaseModel):
    answer: str = Field(..., min_length=1, max_length=10000)


@router.post("/applications/{application_id}/interview-pack")
def generate_interview_pack(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate personalized interview questions grounded in JD and resume."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, current_user.id)

    jd = db.scalar(select(JobDescription).where(JobDescription.application_id == application_id))
    resume_ver = db.scalar(
        select(ResumeVersion).where(ResumeVersion.id == app_record.selected_resume_version_id)
    )
    if jd is None or resume_ver is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing JD or resume.")

    llm = get_chat_model(tier="reasoning").with_structured_output(InterviewPackOutput)
    invoke_payload = {
        "company_name": app_record.company_name,
        "role_title": app_record.role_title,
        "max_questions": 8,
        "jd_json": json.dumps(jd.normalized_requirements or {"raw": jd.original_text}),
        "career_profile_json": json.dumps(
            _load_career_profile_context(db, current_user.id), ensure_ascii=False
        ),
        "company_research_json": json.dumps(
            _load_company_research_context(db, application_id), ensure_ascii=False
        ),
        "resume_text": str(resume_ver.extracted_content.get("raw_text", "")),
    }
    pack: InterviewPackOutput = (INTERVIEW_PACK_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        pack = (INTERVIEW_PACK_PROMPT | llm).invoke(invoke_payload)

    saved_questions = []
    for q in pack.questions:
        row = InterviewQuestion(
            application_id=application_id,
            user_id=current_user.id,
            category=q.category,
            difficulty=q.difficulty,
            priority=q.priority,
            question_text=q.question_text,
            answer_framework={
                "key_concepts": q.key_concepts,
                "answer_framework": q.answer_framework,
            },
        )
        db.add(row)
        db.flush()
        saved_questions.append(
            {
                "id": str(row.id),
                "category": row.category,
                "difficulty": row.difficulty,
                "priority": row.priority,
                "question_text": row.question_text,
                "answer_framework": row.answer_framework,
            }
        )

    db.commit()
    return {"questions": saved_questions, "study_focus": pack.study_focus}


def _serialize_question(row: InterviewQuestion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "application_id": str(row.application_id) if row.application_id else None,
        "topic": row.topic,
        "category": row.category,
        "difficulty": row.difficulty,
        "priority": row.priority,
        "question_text": row.question_text,
        "answer_framework": row.answer_framework,
        "is_practiced": row.is_practiced,
        "is_saved": row.is_saved,
        "user_notes": row.user_notes,
    }


def _serialize_prep_session(s: InterviewPrepSession) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "resume_version_id": str(s.resume_version_id) if s.resume_version_id else None,
        "resume_reference": s.resume_reference,
        "source_type": s.source_type,
        "study_focus": s.study_focus,
        "question_count": len(s.question_ids or []),
        "has_pdf": bool(s.pdf_storage_key),
        "created_at": s.created_at.isoformat(),
    }


@router.post("/interview-prep/preview-resume")
async def preview_external_resume_for_prep(
    current_user: Annotated[User, Depends(get_current_user)],
    file: Annotated[UploadFile, File(...)],
) -> dict[str, Any]:
    """Parse and preview an external PDF or DOCX resume for Interview Prep without modifying Master Resume."""
    del current_user
    cfg = get_settings()
    raw_bytes = await file.read()
    try:
        parsed = validate_and_parse_document(
            raw_bytes,
            file.filename or "resume.pdf",
            max_size_bytes=cfg.max_upload_size_bytes,
            max_pdf_pages=cfg.max_pdf_pages,
        )
    except DocumentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if parsed.file_type not in {"pdf", "docx", "txt"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported resume format. Please upload a PDF or DOCX file.",
        )
    if not parsed.text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not extract readable text from the uploaded resume.",
        )
    return {
        "filename": file.filename or f"resume.{parsed.file_type}",
        "file_type": parsed.file_type,
        "page_count": parsed.page_count,
        "text_preview": parsed.text[:4000],
        "warnings": parsed.warnings,
    }


@router.post("/interview-prep/generate")
async def generate_resume_interview_prep(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    resume_version_id: Annotated[str | None, Form()] = None,
    max_questions: Annotated[int, Form(ge=3, le=15)] = 10,
    file: Annotated[UploadFile | None, File()] = None,
) -> dict[str, Any]:
    """Generate personalized resume-based Q&A and an automatic downloadable PDF (no JD/company/role required)."""
    _ensure_prep_sessions_table(db)
    cfg = get_settings()

    resume_text = ""
    resume_reference = "Master Resume"
    source_type = "existing"
    resolved_version_id: UUID | None = None
    resume_preview = ""

    if file is not None and (file.filename or "").strip():
        raw_bytes = await file.read()
        try:
            parsed = validate_and_parse_document(
                raw_bytes,
                file.filename or "resume.pdf",
                max_size_bytes=cfg.max_upload_size_bytes,
                max_pdf_pages=cfg.max_pdf_pages,
            )
        except DocumentValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if parsed.file_type not in {"pdf", "docx", "txt"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported resume format. Please upload a PDF or DOCX file.",
            )
        resume_text = parsed.text.strip()
        if not resume_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded resume contains no readable text.",
            )
        resume_reference = file.filename or f"Uploaded_Resume.{parsed.file_type}"
        source_type = "external_upload"
        resume_preview = resume_text[:4000]
    else:
        rv: ResumeVersion | None = None
        if resume_version_id and resume_version_id.strip():
            try:
                rv_uuid = UUID(resume_version_id.strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid resume_version_id."
                ) from exc
            rv = db.scalar(select(ResumeVersion).where(ResumeVersion.id == rv_uuid))
            if rv is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
            assert_record_ownership(rv.user_id, current_user.id)
        else:
            rv = db.scalar(
                select(ResumeVersion)
                .where(
                    ResumeVersion.user_id == current_user.id,
                    ResumeVersion.version_type.in_(["original", "user_updated"]),
                )
                .order_by(ResumeVersion.created_at.desc())
            )
            if rv is None:
                rv = db.scalar(
                    select(ResumeVersion)
                    .where(ResumeVersion.user_id == current_user.id)
                    .order_by(ResumeVersion.created_at.desc())
                )
        if rv is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="No resume found. Please select an existing resume or upload a PDF/DOCX resume.",
            )
        resolved_version_id = rv.id
        resume_reference = rv.display_name
        ec = rv.extracted_content or {}
        if ec.get("raw_text"):
            resume_text = str(ec["raw_text"]).strip()
        else:
            parts = [
                str(ec.get("candidate_header", "")),
                str(ec.get("summary", "")),
                ", ".join(str(s) for s in ec.get("skills", [])),
                "\n".join(
                    str(b.get("claim_text", b)) if isinstance(b, dict) else str(b)
                    for b in ec.get("experience_bullets", [])
                ),
                "\n".join(
                    str(p.get("claim_text", p)) if isinstance(p, dict) else str(p)
                    for p in ec.get("project_bullets", [])
                ),
            ]
            resume_text = "\n\n".join(p for p in parts if p.strip()).strip()
        if not resume_text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Selected resume has no readable content.",
            )
        resume_preview = resume_text[:4000]

    resume_hash = hashlib.sha256(resume_text.encode("utf-8")).hexdigest()
    llm = get_chat_model(tier="reasoning").with_structured_output(InterviewPackOutput)
    invoke_payload = {
        "resume_reference": resume_reference,
        "max_questions": max_questions,
        "career_profile_json": json.dumps(
            _load_career_profile_context(db, current_user.id), ensure_ascii=False
        ),
        "resume_text": resume_text[:10000],
    }
    pack: InterviewPackOutput = (RESUME_INTERVIEW_PREP_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        pack = (RESUME_INTERVIEW_PREP_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI did not return interview questions. Please retry.",
        )

    session_id = uuid4()
    saved_questions: list[dict[str, Any]] = []
    question_ids: list[str] = []
    for q in pack.questions:
        detailed = q.detailed_explanation or q.answer_framework or q.one_line_answer
        spoken = q.interview_ready_response or detailed or q.one_line_answer
        row = InterviewQuestion(
            application_id=None,
            user_id=current_user.id,
            topic=q.topic or q.category.replace("_", " ").title(),
            category=q.category,
            difficulty=q.difficulty,
            priority=q.priority,
            question_text=q.question_text,
            answer_framework={
                "prep_session_id": str(session_id),
                "definition": q.definition,
                "one_line_answer": q.one_line_answer,
                "interview_ready_response": spoken,
                "detailed_explanation": detailed,
                "technical_points": q.technical_points,
                "example": q.example,
                "follow_up_questions": q.follow_up_questions,
                "key_concepts": q.key_concepts,
                "answer_framework": q.answer_framework or detailed,
            },
        )
        db.add(row)
        db.flush()
        question_ids.append(str(row.id))
        saved_questions.append(_serialize_question(row))

    pdf_title = f"NEXORA AI — Interview Preparation ({resume_reference})"
    pdf_bytes = export_interview_prep_to_pdf(pdf_title, saved_questions)
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Automatic PDF generation failed validation.",
        )

    pdf_key = f"users/{current_user.id}/interview-prep/{session_id}.pdf"
    ObjectStorageService().put_private_bytes(pdf_key, pdf_bytes, "application/pdf")

    prep_session = InterviewPrepSession(
        id=session_id,
        user_id=current_user.id,
        resume_version_id=resolved_version_id,
        resume_reference=resume_reference[:255],
        source_type=source_type,
        resume_hash=resume_hash,
        study_focus=pack.study_focus,
        question_ids=question_ids,
        pdf_storage_key=pdf_key,
    )
    db.add(prep_session)
    db.commit()
    db.refresh(prep_session)

    return {
        "session": _serialize_prep_session(prep_session),
        "questions": saved_questions,
        "study_focus": pack.study_focus,
        "resume_preview": resume_preview,
    }


@router.get("/interview-prep/sessions")
def list_interview_prep_sessions(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """List saved resume-based interview preparation sessions for the current user."""
    _ensure_prep_sessions_table(db)
    rows = list(
        db.scalars(
            select(InterviewPrepSession)
            .where(InterviewPrepSession.user_id == current_user.id)
            .order_by(InterviewPrepSession.created_at.desc())
        )
    )
    return [_serialize_prep_session(s) for s in rows]


@router.get("/interview-prep/sessions/{session_id}")
def get_interview_prep_session(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Retrieve a saved interview preparation session and its questions/answers."""
    _ensure_prep_sessions_table(db)
    sess = db.scalar(select(InterviewPrepSession).where(InterviewPrepSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation session not found.")
    assert_record_ownership(sess.user_id, current_user.id)

    q_uuids = [UUID(qid) for qid in (sess.question_ids or [])]
    questions: list[dict[str, Any]] = []
    if q_uuids:
        rows = list(
            db.scalars(
                select(InterviewQuestion)
                .where(
                    InterviewQuestion.user_id == current_user.id,
                    InterviewQuestion.id.in_(q_uuids),
                )
                .order_by(InterviewQuestion.priority.asc())
            )
        )
        questions = [_serialize_question(r) for r in rows]

    return {
        "session": _serialize_prep_session(sess),
        "questions": questions,
        "study_focus": sess.study_focus,
    }


@router.get("/interview-prep/sessions/{session_id}/pdf")
def download_interview_prep_session_pdf(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Download the stored PDF for a specific Interview Preparation session."""
    _ensure_prep_sessions_table(db)
    sess = db.scalar(select(InterviewPrepSession).where(InterviewPrepSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation session not found.")
    assert_record_ownership(sess.user_id, current_user.id)

    storage = ObjectStorageService()
    pdf_bytes: bytes | None = None
    if sess.pdf_storage_key:
        try:
            pdf_bytes = storage.get_private_bytes(sess.pdf_storage_key)
        except Exception:
            pdf_bytes = None

    if pdf_bytes is None:
        q_uuids = [UUID(qid) for qid in (sess.question_ids or [])]
        rows = (
            list(
                db.scalars(
                    select(InterviewQuestion).where(
                        InterviewQuestion.user_id == current_user.id,
                        InterviewQuestion.id.in_(q_uuids),
                    )
                )
            )
            if q_uuids
            else []
        )
        serialized = [_serialize_question(r) for r in rows]
        pdf_bytes = export_interview_prep_to_pdf(
            f"NEXORA AI — Interview Preparation ({sess.resume_reference})",
            serialized,
        )
        pdf_key = f"users/{current_user.id}/interview-prep/{sess.id}.pdf"
        storage.put_private_bytes(pdf_key, pdf_bytes, "application/pdf")
        sess.pdf_storage_key = pdf_key
        db.commit()

    safe_ref = re.sub(r"[^A-Za-z0-9_-]+", "_", sess.resume_reference).strip("_") or "Resume"
    filename = f"NEXORA_Interview_Prep_{safe_ref}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/interview-prep/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_interview_prep_session(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete an Interview Preparation session and its stored PDF."""
    _ensure_prep_sessions_table(db)
    sess = db.scalar(select(InterviewPrepSession).where(InterviewPrepSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation session not found.")
    assert_record_ownership(sess.user_id, current_user.id)

    if sess.pdf_storage_key:
        try:
            ObjectStorageService().delete_private_object(sess.pdf_storage_key)
        except Exception:
            pass
    db.delete(sess)
    db.commit()


class PracticeEvaluateRequest(BaseModel):
    answer: str = Field(..., min_length=5, max_length=10000)


@router.post("/interview-prep/questions/{question_id}/evaluate")
def evaluate_practice_answer(
    question_id: UUID,
    payload: PracticeEvaluateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Evaluate a user's practice answer to an interview prep question using AI."""
    row = db.scalar(select(InterviewQuestion).where(InterviewQuestion.id == question_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    assert_record_ownership(row.user_id, current_user.id)

    llm = get_chat_model(tier="fast").with_structured_output(PracticeAnswerEvaluation)
    evaluation: PracticeAnswerEvaluation = (PRACTICE_ANSWER_EVAL_PROMPT | llm).invoke(
        {
            "category": row.category,
            "topic": row.topic or "Technical",
            "question": row.question_text,
            "reference_json": json.dumps(row.answer_framework or {}, ensure_ascii=False),
            "user_answer": payload.answer.strip(),
        }
    )
    eval_dict = evaluation.model_dump()
    updated_fw = dict(row.answer_framework or {})
    updated_fw["last_evaluation"] = eval_dict
    updated_fw["last_user_answer"] = payload.answer.strip()
    row.answer_framework = updated_fw
    row.is_practiced = True
    db.commit()
    return {"question_id": str(row.id), "evaluation": eval_dict, "is_practiced": True}


@router.get("/applications/{application_id}/interview-questions")
def list_interview_questions(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """List saved interview preparation questions for an application."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, current_user.id)

    rows = list(
        db.scalars(
            select(InterviewQuestion)
            .where(
                InterviewQuestion.application_id == application_id,
                InterviewQuestion.user_id == current_user.id,
            )
            .order_by(InterviewQuestion.priority.asc())
        )
    )
    return [
        {
            "id": str(r.id),
            "category": r.category,
            "difficulty": r.difficulty,
            "priority": r.priority,
            "question_text": r.question_text,
            "answer_framework": r.answer_framework,
            "is_practiced": r.is_practiced,
        }
        for r in rows
    ]


@router.post("/applications/{application_id}/mock-interviews")
def start_mock_interview(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    payload: StartMockInterviewRequest | None = None,
) -> dict[str, Any]:
    """Start a cyclic LangGraph text or voice mock interview session."""
    mode = payload.mode if payload else "text"
    if mode == "voice":
        latest_consent = db.scalar(
            select(ConsentRecord)
            .where(
                ConsentRecord.user_id == current_user.id,
                ConsentRecord.consent_type == "voice_recording",
            )
            .order_by(ConsentRecord.created_at.desc())
        )
        if latest_consent is None or not latest_consent.granted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Explicit voice recording consent is required before starting voice mode.",
            )

    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, current_user.id)

    questions = list(
        db.scalars(
            select(InterviewQuestion.question_text)
            .where(
                InterviewQuestion.application_id == application_id,
                InterviewQuestion.user_id == current_user.id,
            )
            .limit(5)
        )
    )
    if not questions:
        questions = [
            f"Walk me through a project that best prepares you for {app_record.role_title}.",
            f"Why are you interested in {app_record.company_name} and this role?",
            "Describe a challenging technical bug you diagnosed and how you resolved it.",
        ]

    session = InterviewSession(
        application_id=application_id,
        user_id=current_user.id,
        mode=mode,
        status="in_progress",
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    graph = build_mock_interview_graph(checkpointer=_get_mock_checkpointer())
    paused = graph.invoke(
        {"session_id": str(session.id), "questions": questions, "current_index": 0},
        config={"configurable": {"thread_id": f"mock-{session.id}"}},
    )
    interrupt_info = paused["__interrupt__"][0].value
    return {
        "session_id": str(session.id),
        "status": "in_progress",
        "current_question": interrupt_info["question"],
        "question_index": interrupt_info["question_index"],
    }


@router.post("/mock-interviews/{session_id}/answer")
def submit_mock_answer(
    session_id: UUID,
    payload: MockAnswerRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Submit a candidate answer, evaluate with rubric, and return next question or summary."""
    session = db.scalar(select(InterviewSession).where(InterviewSession.id == session_id))
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    assert_record_ownership(session.user_id, current_user.id)

    graph = build_mock_interview_graph(checkpointer=_get_mock_checkpointer())
    result = graph.invoke(
        Command(resume={"answer": payload.answer}),
        config={"configurable": {"thread_id": f"mock-{session.id}"}},
    )
    latest_eval = result["evaluations"][-1]
    db.add(
        InterviewAnswer(
            session_id=session.id,
            user_id=current_user.id,
            question_text=latest_eval["question"],
            user_answer_text=payload.answer,
            rubric_scores=latest_eval["evaluation"],
            feedback_markdown="\n".join(latest_eval["evaluation"].get("improvements", [])),
        )
    )

    next_q = None
    if "__interrupt__" in result:
        next_q = result["__interrupt__"][0].value["question"]
    else:
        session.status = "completed"
        session.completed_at = datetime.now(UTC)
        evals = result.get("evaluations", [])
        dim_avgs: dict[str, float] = {}
        for dim in (
            "technical_correctness",
            "relevance",
            "structure_clarity",
            "evidence_examples",
            "conciseness",
        ):
            vals = [e["evaluation"][dim] for e in evals if dim in e.get("evaluation", {})]
            if vals:
                dim_avgs[dim] = round(sum(vals) / len(vals), 2)
        session.overall_summary = {"questions_answered": len(evals), "dimension_averages": dim_avgs}

    db.commit()
    return {
        "evaluation": latest_eval["evaluation"],
        "next_question": next_q,
        "completed": session.status == "completed",
        "overall_summary": session.overall_summary if session.status == "completed" else None,
    }


@router.get("/applications/{application_id}/mock-interviews")
def list_mock_interview_sessions(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """List past text and voice mock interview sessions for an application."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, current_user.id)

    sessions = list(
        db.scalars(
            select(InterviewSession)
            .where(
                InterviewSession.application_id == application_id,
                InterviewSession.user_id == current_user.id,
            )
            .order_by(InterviewSession.created_at.desc())
        )
    )
    return [
        {
            "session_id": str(s.id),
            "mode": s.mode,
            "status": s.status,
            "overall_summary": s.overall_summary,
            "created_at": s.created_at.isoformat(),
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
        }
        for s in sessions
    ]


@router.post("/applications/{application_id}/supporting-docs")
def generate_supporting_docs(
    application_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate truthful cover letter and recruiter email drafts."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, current_user.id)

    jd = db.scalar(select(JobDescription).where(JobDescription.application_id == application_id))
    resume_id = app_record.approved_resume_version_id or app_record.selected_resume_version_id
    resume_ver = db.scalar(select(ResumeVersion).where(ResumeVersion.id == resume_id))
    if jd is None or resume_ver is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing JD or resume.")

    llm = get_chat_model(tier="reasoning").with_structured_output(SupportingDocsOutput)
    docs: SupportingDocsOutput = (SUPPORTING_DOCS_PROMPT | llm).invoke(
        {
            "company_name": app_record.company_name,
            "role_title": app_record.role_title,
            "jd_json": json.dumps(jd.normalized_requirements or {"raw": jd.original_text}),
            "resume_json": json.dumps(resume_ver.extracted_content),
        }
    )

    cl_payload = {"markdown": docs.cover_letter_markdown}
    em_payload = {"subject": docs.recruiter_email_subject, "body": docs.recruiter_email_body}

    for art_type, payload in (("cover_letter", cl_payload), ("recruiter_email", em_payload)):
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
        db.add(
            GeneratedArtifact(
                application_id=application_id,
                user_id=current_user.id,
                artifact_type=art_type,
                version_number=1,
                source_references={"resume_version_id": str(resume_ver.id)},
                content=payload,
                content_hash=hashlib.sha256(encoded).hexdigest(),
                approval_status="draft",
            )
        )
    db.commit()
    return docs.model_dump()


class StandaloneInterviewPrepRequest(BaseModel):
    resume_version_id: UUID | None = None
    application_id: UUID | None = None
    company_name: str = ""
    role_title: str = ""
    jd_text: str = ""
    max_questions: int = Field(default=8, ge=2, le=15)


class QuestionUpdateRequest(BaseModel):
    is_practiced: bool | None = None
    is_saved: bool | None = None
    user_notes: str | None = None


class StandaloneMockInterviewRequest(BaseModel):
    mode: Literal["text", "voice"] = "text"
    round_type: Literal["hr", "technical", "coding", "project", "resume", "jd"] = "technical"
    resume_version_id: UUID | None = None
    application_id: UUID | None = None
    company_name: str = ""
    role_title: str = ""
    jd_text: str = ""
    max_questions: int = Field(default=8, ge=2, le=15)


@router.post("/interview-prep/standalone")
def generate_standalone_interview_prep(
    payload: StandaloneInterviewPrepRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Generate topic-wise Interview Preparation Study Material from any combination of inputs."""
    resume_text = ""
    if payload.resume_version_id is not None:
        rv = db.scalar(select(ResumeVersion).where(ResumeVersion.id == payload.resume_version_id))
        if rv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
        assert_record_ownership(rv.user_id, current_user.id)
        resume_text = str(rv.extracted_content.get("raw_text", ""))
    else:
        latest_rv = db.scalar(
            select(ResumeVersion)
            .where(ResumeVersion.user_id == current_user.id)
            .order_by(ResumeVersion.created_at.desc())
        )
        if latest_rv is not None:
            resume_text = str(latest_rv.extracted_content.get("raw_text", ""))

    jd_text = payload.jd_text.strip()
    if payload.application_id is not None and not jd_text:
        jd = db.scalar(
            select(JobDescription).where(JobDescription.application_id == payload.application_id)
        )
        if jd is not None:
            jd_text = jd.original_text

    if not resume_text.strip() and not jd_text and not payload.role_title.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide a resume, job description, or target role to generate interview prep.",
        )

    llm = get_chat_model(tier="reasoning").with_structured_output(InterviewPackOutput)
    invoke_payload = {
        "company_name": payload.company_name.strip() or "Target Company",
        "role_title": payload.role_title.strip() or "Target Role",
        "max_questions": payload.max_questions,
        "jd_json": json.dumps({"raw": jd_text or "General role preparation"}),
        "career_profile_json": json.dumps(
            _load_career_profile_context(db, current_user.id), ensure_ascii=False
        ),
        "company_research_json": json.dumps(
            _load_company_research_context(db, payload.application_id), ensure_ascii=False
        ),
        "resume_text": resume_text[:8000] or "No resume provided",
    }
    pack: InterviewPackOutput = (INTERVIEW_PACK_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        pack = (INTERVIEW_PACK_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI did not return interview questions. Please retry.",
        )

    saved_questions = []
    for q in pack.questions:
        row = InterviewQuestion(
            application_id=payload.application_id,
            user_id=current_user.id,
            topic=q.topic or q.category.replace("_", " ").title(),
            category=q.category,
            difficulty=q.difficulty,
            priority=q.priority,
            question_text=q.question_text,
            answer_framework={
                "definition": q.definition,
                "one_line_answer": q.one_line_answer,
                "detailed_explanation": q.detailed_explanation,
                "technical_points": q.technical_points,
                "example": q.example,
                "follow_up_questions": q.follow_up_questions,
                "key_concepts": q.key_concepts,
                "answer_framework": q.answer_framework or q.detailed_explanation or q.one_line_answer,
            },
        )
        db.add(row)
        db.flush()
        saved_questions.append(
            {
                "id": str(row.id),
                "topic": row.topic,
                "category": row.category,
                "difficulty": row.difficulty,
                "priority": row.priority,
                "question_text": row.question_text,
                "answer_framework": row.answer_framework,
                "is_practiced": row.is_practiced,
                "is_saved": row.is_saved,
                "user_notes": row.user_notes,
            }
        )

    db.commit()
    return {"questions": saved_questions, "study_focus": pack.study_focus}


def _serialize_question(row: InterviewQuestion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "application_id": str(row.application_id) if row.application_id else None,
        "topic": row.topic,
        "category": row.category,
        "difficulty": row.difficulty,
        "priority": row.priority,
        "question_text": row.question_text,
        "answer_framework": row.answer_framework,
        "is_practiced": row.is_practiced,
        "is_saved": row.is_saved,
        "user_notes": row.user_notes,
    }


def _serialize_prep_session(s: InterviewPrepSession) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "resume_version_id": str(s.resume_version_id) if s.resume_version_id else None,
        "resume_reference": s.resume_reference,
        "source_type": s.source_type,
        "study_focus": s.study_focus,
        "question_count": len(s.question_ids or []),
        "has_pdf": bool(s.pdf_storage_key),
        "created_at": s.created_at.isoformat(),
    }


@router.post("/interview-prep/preview-resume")
async def preview_external_resume_for_prep(
    current_user: Annotated[User, Depends(get_current_user)],
    file: Annotated[UploadFile, File(...)],
) -> dict[str, Any]:
    """Parse and preview an external PDF or DOCX resume for Interview Prep without modifying Master Resume."""
    del current_user
    cfg = get_settings()
    raw_bytes = await file.read()
    try:
        parsed = validate_and_parse_document(
            raw_bytes,
            file.filename or "resume.pdf",
            max_size_bytes=cfg.max_upload_size_bytes,
            max_pdf_pages=cfg.max_pdf_pages,
        )
    except DocumentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if parsed.file_type not in {"pdf", "docx", "txt"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported resume format. Please upload a PDF or DOCX file.",
        )
    if not parsed.text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not extract readable text from the uploaded resume.",
        )
    return {
        "filename": file.filename or f"resume.{parsed.file_type}",
        "file_type": parsed.file_type,
        "page_count": parsed.page_count,
        "text_preview": parsed.text[:4000],
        "warnings": parsed.warnings,
    }


@router.post("/interview-prep/generate")
async def generate_resume_interview_prep(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    resume_version_id: Annotated[str | None, Form()] = None,
    max_questions: Annotated[int, Form(ge=3, le=15)] = 10,
    file: Annotated[UploadFile | None, File()] = None,
) -> dict[str, Any]:
    """Generate personalized resume-based Q&A and an automatic downloadable PDF (no JD/company/role required)."""
    _ensure_prep_sessions_table(db)
    cfg = get_settings()

    resume_text = ""
    resume_reference = "Master Resume"
    source_type = "existing"
    resolved_version_id: UUID | None = None
    resume_preview = ""

    if file is not None and (file.filename or "").strip():
        raw_bytes = await file.read()
        try:
            parsed = validate_and_parse_document(
                raw_bytes,
                file.filename or "resume.pdf",
                max_size_bytes=cfg.max_upload_size_bytes,
                max_pdf_pages=cfg.max_pdf_pages,
            )
        except DocumentValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if parsed.file_type not in {"pdf", "docx", "txt"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported resume format. Please upload a PDF or DOCX file.",
            )
        resume_text = parsed.text.strip()
        if not resume_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded resume contains no readable text.",
            )
        resume_reference = file.filename or f"Uploaded_Resume.{parsed.file_type}"
        source_type = "external_upload"
        resume_preview = resume_text[:4000]
    else:
        rv: ResumeVersion | None = None
        if resume_version_id and resume_version_id.strip():
            try:
                rv_uuid = UUID(resume_version_id.strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid resume_version_id."
                ) from exc
            rv = db.scalar(select(ResumeVersion).where(ResumeVersion.id == rv_uuid))
            if rv is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
            assert_record_ownership(rv.user_id, current_user.id)
        else:
            rv = db.scalar(
                select(ResumeVersion)
                .where(
                    ResumeVersion.user_id == current_user.id,
                    ResumeVersion.version_type.in_(["original", "user_updated"]),
                )
                .order_by(ResumeVersion.created_at.desc())
            )
            if rv is None:
                rv = db.scalar(
                    select(ResumeVersion)
                    .where(ResumeVersion.user_id == current_user.id)
                    .order_by(ResumeVersion.created_at.desc())
                )
        if rv is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="No resume found. Please select an existing resume or upload a PDF/DOCX resume.",
            )
        resolved_version_id = rv.id
        resume_reference = rv.display_name
        ec = rv.extracted_content or {}
        if ec.get("raw_text"):
            resume_text = str(ec["raw_text"]).strip()
        else:
            parts = [
                str(ec.get("candidate_header", "")),
                str(ec.get("summary", "")),
                ", ".join(str(s) for s in ec.get("skills", [])),
                "\n".join(
                    str(b.get("claim_text", b)) if isinstance(b, dict) else str(b)
                    for b in ec.get("experience_bullets", [])
                ),
                "\n".join(
                    str(p.get("claim_text", p)) if isinstance(p, dict) else str(p)
                    for p in ec.get("project_bullets", [])
                ),
            ]
            resume_text = "\n\n".join(p for p in parts if p.strip()).strip()
        if not resume_text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Selected resume has no readable content.",
            )
        resume_preview = resume_text[:4000]

    resume_hash = hashlib.sha256(resume_text.encode("utf-8")).hexdigest()
    llm = get_chat_model(tier="reasoning").with_structured_output(InterviewPackOutput)
    invoke_payload = {
        "resume_reference": resume_reference,
        "max_questions": max_questions,
        "career_profile_json": json.dumps(
            _load_career_profile_context(db, current_user.id), ensure_ascii=False
        ),
        "resume_text": resume_text[:10000],
    }
    pack: InterviewPackOutput = (RESUME_INTERVIEW_PREP_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        pack = (RESUME_INTERVIEW_PREP_PROMPT | llm).invoke(invoke_payload)
    if not pack.questions:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI did not return interview questions. Please retry.",
        )

    session_id = uuid4()
    saved_questions: list[dict[str, Any]] = []
    question_ids: list[str] = []
    for q in pack.questions:
        detailed = q.detailed_explanation or q.answer_framework or q.one_line_answer
        spoken = q.interview_ready_response or detailed or q.one_line_answer
        row = InterviewQuestion(
            application_id=None,
            user_id=current_user.id,
            topic=q.topic or q.category.replace("_", " ").title(),
            category=q.category,
            difficulty=q.difficulty,
            priority=q.priority,
            question_text=q.question_text,
            answer_framework={
                "prep_session_id": str(session_id),
                "definition": q.definition,
                "one_line_answer": q.one_line_answer,
                "interview_ready_response": spoken,
                "detailed_explanation": detailed,
                "technical_points": q.technical_points,
                "example": q.example,
                "follow_up_questions": q.follow_up_questions,
                "key_concepts": q.key_concepts,
                "answer_framework": q.answer_framework or detailed,
            },
        )
        db.add(row)
        db.flush()
        question_ids.append(str(row.id))
        saved_questions.append(_serialize_question(row))

    pdf_title = f"NEXORA AI — Interview Preparation ({resume_reference})"
    pdf_bytes = export_interview_prep_to_pdf(pdf_title, saved_questions)
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Automatic PDF generation failed validation.",
        )

    pdf_key = f"users/{current_user.id}/interview-prep/{session_id}.pdf"
    ObjectStorageService().put_private_bytes(pdf_key, pdf_bytes, "application/pdf")

    prep_session = InterviewPrepSession(
        id=session_id,
        user_id=current_user.id,
        resume_version_id=resolved_version_id,
        resume_reference=resume_reference[:255],
        source_type=source_type,
        resume_hash=resume_hash,
        study_focus=pack.study_focus,
        question_ids=question_ids,
        pdf_storage_key=pdf_key,
    )
    db.add(prep_session)
    db.commit()
    db.refresh(prep_session)

    return {
        "session": _serialize_prep_session(prep_session),
        "questions": saved_questions,
        "study_focus": pack.study_focus,
        "resume_preview": resume_preview,
    }


@router.get("/interview-prep/sessions")
def list_interview_prep_sessions(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """List saved resume-based interview preparation sessions for the current user."""
    _ensure_prep_sessions_table(db)
    rows = list(
        db.scalars(
            select(InterviewPrepSession)
            .where(InterviewPrepSession.user_id == current_user.id)
            .order_by(InterviewPrepSession.created_at.desc())
        )
    )
    return [_serialize_prep_session(s) for s in rows]


@router.get("/interview-prep/sessions/{session_id}")
def get_interview_prep_session(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Retrieve a saved interview preparation session and its questions/answers."""
    _ensure_prep_sessions_table(db)
    sess = db.scalar(select(InterviewPrepSession).where(InterviewPrepSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation session not found.")
    assert_record_ownership(sess.user_id, current_user.id)

    q_uuids = [UUID(qid) for qid in (sess.question_ids or [])]
    questions: list[dict[str, Any]] = []
    if q_uuids:
        rows = list(
            db.scalars(
                select(InterviewQuestion)
                .where(
                    InterviewQuestion.user_id == current_user.id,
                    InterviewQuestion.id.in_(q_uuids),
                )
                .order_by(InterviewQuestion.priority.asc())
            )
        )
        questions = [_serialize_question(r) for r in rows]

    return {
        "session": _serialize_prep_session(sess),
        "questions": questions,
        "study_focus": sess.study_focus,
    }


@router.get("/interview-prep/sessions/{session_id}/pdf")
def download_interview_prep_session_pdf(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Download the stored PDF for a specific Interview Preparation session."""
    _ensure_prep_sessions_table(db)
    sess = db.scalar(select(InterviewPrepSession).where(InterviewPrepSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation session not found.")
    assert_record_ownership(sess.user_id, current_user.id)

    storage = ObjectStorageService()
    pdf_bytes: bytes | None = None
    if sess.pdf_storage_key:
        try:
            pdf_bytes = storage.get_private_bytes(sess.pdf_storage_key)
        except Exception:
            pdf_bytes = None

    if pdf_bytes is None:
        q_uuids = [UUID(qid) for qid in (sess.question_ids or [])]
        rows = (
            list(
                db.scalars(
                    select(InterviewQuestion).where(
                        InterviewQuestion.user_id == current_user.id,
                        InterviewQuestion.id.in_(q_uuids),
                    )
                )
            )
            if q_uuids
            else []
        )
        serialized = [_serialize_question(r) for r in rows]
        pdf_bytes = export_interview_prep_to_pdf(
            f"NEXORA AI — Interview Preparation ({sess.resume_reference})",
            serialized,
        )
        pdf_key = f"users/{current_user.id}/interview-prep/{sess.id}.pdf"
        storage.put_private_bytes(pdf_key, pdf_bytes, "application/pdf")
        sess.pdf_storage_key = pdf_key
        db.commit()

    safe_ref = re.sub(r"[^A-Za-z0-9_-]+", "_", sess.resume_reference).strip("_") or "Resume"
    filename = f"NEXORA_Interview_Prep_{safe_ref}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/interview-prep/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_interview_prep_session(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete an Interview Preparation session and its stored PDF."""
    _ensure_prep_sessions_table(db)
    sess = db.scalar(select(InterviewPrepSession).where(InterviewPrepSession.id == session_id))
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation session not found.")
    assert_record_ownership(sess.user_id, current_user.id)

    if sess.pdf_storage_key:
        try:
            ObjectStorageService().delete_private_object(sess.pdf_storage_key)
        except Exception:
            pass
    db.delete(sess)
    db.commit()


class PracticeEvaluateRequest(BaseModel):
    answer: str = Field(..., min_length=5, max_length=10000)


@router.post("/interview-prep/questions/{question_id}/evaluate")
def evaluate_practice_answer(
    question_id: UUID,
    payload: PracticeEvaluateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Evaluate a user's practice answer to an interview prep question using AI."""
    row = db.scalar(select(InterviewQuestion).where(InterviewQuestion.id == question_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    assert_record_ownership(row.user_id, current_user.id)

    llm = get_chat_model(tier="fast").with_structured_output(PracticeAnswerEvaluation)
    evaluation: PracticeAnswerEvaluation = (PRACTICE_ANSWER_EVAL_PROMPT | llm).invoke(
        {
            "category": row.category,
            "topic": row.topic or "Technical",
            "question": row.question_text,
            "reference_json": json.dumps(row.answer_framework or {}, ensure_ascii=False),
            "user_answer": payload.answer.strip(),
        }
    )
    eval_dict = evaluation.model_dump()
    updated_fw = dict(row.answer_framework or {})
    updated_fw["last_evaluation"] = eval_dict
    updated_fw["last_user_answer"] = payload.answer.strip()
    row.answer_framework = updated_fw
    row.is_practiced = True
    db.commit()
    return {"question_id": str(row.id), "evaluation": eval_dict, "is_practiced": True}


@router.get("/interview-questions")
def list_all_interview_questions(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    application_id: Annotated[UUID | None, Query()] = None,
) -> list[dict[str, Any]]:
    """List all interview questions for the user, optionally filtered by application."""
    stmt = select(InterviewQuestion).where(InterviewQuestion.user_id == current_user.id)
    if application_id is not None:
        stmt = stmt.where(InterviewQuestion.application_id == application_id)
    rows = list(db.scalars(stmt.order_by(InterviewQuestion.priority.asc(), InterviewQuestion.created_at.desc())))
    return [
        {
            "id": str(r.id),
            "application_id": str(r.application_id) if r.application_id else None,
            "topic": r.topic,
            "category": r.category,
            "difficulty": r.difficulty,
            "priority": r.priority,
            "question_text": r.question_text,
            "answer_framework": r.answer_framework,
            "is_practiced": r.is_practiced,
            "is_saved": r.is_saved,
            "user_notes": r.user_notes,
        }
        for r in rows
    ]


@router.patch("/interview-questions/{question_id}")
def update_interview_question(
    question_id: UUID,
    payload: QuestionUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Mark an interview question practiced, bookmarked, or update personal notes."""
    row = db.scalar(select(InterviewQuestion).where(InterviewQuestion.id == question_id))
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    assert_record_ownership(row.user_id, current_user.id)

    if payload.is_practiced is not None:
        row.is_practiced = payload.is_practiced
    if payload.is_saved is not None:
        row.is_saved = payload.is_saved
    if payload.user_notes is not None:
        row.user_notes = payload.user_notes
    db.commit()
    return {
        "id": str(row.id),
        "is_practiced": row.is_practiced,
        "is_saved": row.is_saved,
        "user_notes": row.user_notes,
    }


@router.get("/interview-prep/export")
def export_interview_prep(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[Literal["pdf", "docx"], Query()] = "pdf",
    application_id: Annotated[UUID | None, Query()] = None,
):
    """Export all saved Interview Preparation study material to PDF or DOCX."""
    from app.tools.document_exporter import (
        export_interview_prep_to_docx,
        export_interview_prep_to_pdf,
    )

    stmt = select(InterviewQuestion).where(InterviewQuestion.user_id == current_user.id)
    if application_id is not None:
        stmt = stmt.where(InterviewQuestion.application_id == application_id)
    rows = list(db.scalars(stmt.order_by(InterviewQuestion.priority.asc())))
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No interview preparation questions found to export.",
        )

    items = [
        {
            "topic": r.topic,
            "category": r.category,
            "difficulty": r.difficulty,
            "priority": r.priority,
            "question_text": r.question_text,
            "answer_framework": r.answer_framework,
        }
        for r in rows
    ]
    title = f"NEXORA AI — Interview Study Guide ({current_user.full_name})"
    if format == "docx":
        data = export_interview_prep_to_docx(title, items)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        filename = "NEXORA_Interview_Study_Guide.docx"
    else:
        data = export_interview_prep_to_pdf(title, items)
        media = "application/pdf"
        filename = "NEXORA_Interview_Study_Guide.pdf"

    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/mock-interviews/standalone")
def start_standalone_mock_interview(
    payload: StandaloneMockInterviewRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Start an adaptive Mock Interview session (HR, Technical, Coding, Project, Resume, JD)."""
    if payload.mode == "voice":
        latest_consent = db.scalar(
            select(ConsentRecord)
            .where(
                ConsentRecord.user_id == current_user.id,
                ConsentRecord.consent_type == "voice_recording",
            )
            .order_by(ConsentRecord.created_at.desc())
        )
        if latest_consent is None or not latest_consent.granted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Explicit voice recording consent is required before starting voice mode.",
            )

    resume_text = ""
    if payload.resume_version_id is not None:
        rv = db.scalar(select(ResumeVersion).where(ResumeVersion.id == payload.resume_version_id))
        if rv is not None:
            assert_record_ownership(rv.user_id, current_user.id)
            resume_text = str(rv.extracted_content.get("raw_text", ""))
    else:
        latest_rv = db.scalar(
            select(ResumeVersion)
            .where(ResumeVersion.user_id == current_user.id)
            .order_by(ResumeVersion.created_at.desc())
        )
        if latest_rv is not None:
            resume_text = str(latest_rv.extracted_content.get("raw_text", ""))

    opening_map = {
        "hr": "Tell me about yourself, your career goals, and what motivates you in your next role.",
        "technical": "Walk me through the architecture of the most complex technical system you have built.",
        "coding": "Describe how you would design and optimize an algorithm or API endpoint for high-throughput requests, including edge cases.",
        "project": "Pick your strongest project from your resume and explain the key technical trade-offs you made.",
        "resume": "Looking at your resume, walk me through your most impactful recent experience and measurable outcomes.",
        "jd": f"For the {payload.role_title or 'target'} role{f' at {payload.company_name}' if payload.company_name else ''}, which of your past experiences best prepares you?",
    }
    first_question = opening_map.get(payload.round_type, opening_map["technical"])

    session = InterviewSession(
        application_id=payload.application_id,
        user_id=current_user.id,
        mode=payload.mode,
        category=payload.round_type,
        status="in_progress",
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    graph = build_mock_interview_graph(checkpointer=_get_mock_checkpointer())
    paused = graph.invoke(
        {
            "session_id": str(session.id),
            "questions": [first_question],
            "current_index": 0,
            "adaptive": True,
            "round_type": payload.round_type,
            "max_questions": payload.max_questions,
            "resume_context": resume_text[:2000],
            "jd_context": payload.jd_text[:1500],
        },
        config={"configurable": {"thread_id": f"mock-{session.id}"}},
    )
    interrupt_info = paused["__interrupt__"][0].value
    return {
        "session_id": str(session.id),
        "status": "in_progress",
        "round_type": payload.round_type,
        "current_question": interrupt_info["question"],
        "question_index": interrupt_info["question_index"],
    }


@router.get("/mock-interviews/history")
def list_all_mock_interviews(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """List all mock interview sessions for the user across applications and standalone rounds."""
    sessions = list(
        db.scalars(
            select(InterviewSession)
            .where(InterviewSession.user_id == current_user.id)
            .order_by(InterviewSession.created_at.desc())
        )
    )
    return [
        {
            "id": str(s.id),
            "application_id": str(s.application_id) if s.application_id else None,
            "mode": s.mode,
            "category": s.category,
            "status": s.status,
            "overall_summary": s.overall_summary,
            "created_at": s.created_at.isoformat(),
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
        }
        for s in sessions
    ]


@router.delete("/mock-interviews/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mock_interview(
    session_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a mock interview session and its answers for user privacy."""
    session = db.scalar(select(InterviewSession).where(InterviewSession.id == session_id))
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    assert_record_ownership(session.user_id, current_user.id)
    db.delete(session)
    db.commit()
