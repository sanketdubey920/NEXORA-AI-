"""Conversational Workspace routes with Server-Sent Events (SSE) streaming."""

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.checkpointer import get_langgraph_checkpointer
from app.ai.graphs.application_graph import build_application_pack_graph
from app.ai.graphs.orchestrator_graph import (
    ORCHESTRATOR_SYNTHESIS_PROMPT,
    assess_context_completeness,
    classify_intent_deterministic,
    select_model_tier_for_intent,
)
from app.ai.prompts.advanced_agents import COMPANY_RESEARCH_PROMPT, CompanyResearchReport
from app.ai.providers import (
    classify_llm_error,
    extract_text_from_message,
    get_chat_model,
    has_active_llm_key,
)
from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.permissions import assert_record_ownership
from app.db.session import get_db
from app.models.application import (
    Analysis,
    GeneratedArtifact,
    JobApplication,
    JobDescription,
)
from app.models.career import CareerProfile, ProfileFact, ResumeVersion, UploadedFile
from app.models.conversation import ChatMessage, Conversation
from app.models.user import User
from app.services.ats_readiness_engine import evaluate_ats_readiness
from app.services.career_progress_service import compute_career_progress_metrics
from app.services.rag_indexing_service import index_resume_version, retrieve_application_evidence
from app.services.resume_service import upload_resume_version
from app.services.storage_service import ObjectStorageService
from app.tools.document_exporter import (
    build_resume_filename_stem,
    export_resume_to_docx,
    export_resume_to_pdf,
    extract_full_export_sections,
    extract_master_format_profile,
    preserve_docx_formatting,
)
from app.tools.document_parser import validate_and_parse_universal
from app.tools.safe_web import (
    SSRFBlockedError,
    safe_fetch_page_text,
    search_company_sources,
    search_public_web,
)

logger = logging.getLogger("career_agent")

router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationCreate(BaseModel):
    title: str = Field(default="New Chat", max_length=200)
    application_id: UUID | None = None


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    is_archived: bool | None = None


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    application_id: UUID | None
    is_archived: bool
    active_inspector_payload: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class ChatMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    role: str
    content_markdown: str
    attachment_file_ids: list[str]
    panel_payload: dict[str, Any] | None
    approval_gate: dict[str, Any] | None
    created_at: datetime


class SendMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=20000)
    attachment_file_ids: list[str] = Field(default_factory=list)
    selected_action: Literal[
        "resume_tailoring", "company_research", "ats_check", "interview_prep"
    ] | None = None
    selected_resume_version_id: UUID | None = None


def _sse_event(event_type: str, data: dict[str, Any]) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Create a new chat conversation thread."""
    conv = Conversation(
        user_id=current_user.id,
        title=payload.title.strip() or "New Chat",
        application_id=payload.application_id,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=120)] = None,
):
    """List non-archived conversations for the left sidebar, newest first, with optional search."""
    stmt = select(Conversation).where(
        Conversation.user_id == current_user.id, Conversation.is_archived.is_(False)
    )
    if q and q.strip():
        stmt = stmt.where(Conversation.title.ilike(f"%{q.strip()}%"))
    rows = list(db.scalars(stmt.order_by(Conversation.updated_at.desc())))
    return [ConversationResponse.model_validate(r) for r in rows]


@router.patch("/{conversation_id}", response_model=ConversationResponse)
def update_conversation(
    conversation_id: UUID,
    payload: ConversationUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Rename or archive a conversation."""
    conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id))
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    assert_record_ownership(conv.user_id, current_user.id)

    if payload.title is not None:
        conv.title = payload.title.strip()[:200] or conv.title
    if payload.is_archived is not None:
        conv.is_archived = payload.is_archived
    db.commit()
    db.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Permanently delete a conversation and all its messages."""
    conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id))
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    assert_record_ownership(conv.user_id, current_user.id)
    db.delete(conv)
    db.commit()


@router.get("/{conversation_id}/messages", response_model=list[ChatMessageResponse])
def get_messages(
    conversation_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Fetch chronological messages for a conversation."""
    conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id))
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    assert_record_ownership(conv.user_id, current_user.id)

    msgs = list(
        db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.conversation_id == conversation_id,
                ChatMessage.user_id == current_user.id,
            )
            .order_by(ChatMessage.created_at.asc())
        )
    )
    return [ChatMessageResponse.model_validate(m) for m in msgs]


@router.post("/{conversation_id}/messages")
async def send_message_stream(
    conversation_id: UUID,
    payload: SendMessageRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Persist user message and stream AI Career Agent response via SSE."""
    conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id))
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    assert_record_ownership(conv.user_id, current_user.id)

    user_msg = ChatMessage(
        conversation_id=conv.id,
        user_id=current_user.id,
        role="user",
        content_markdown=payload.content,
        attachment_file_ids=payload.attachment_file_ids,
    )
    db.add(user_msg)
    if conv.title == "New Chat":
        conv.title = payload.content.strip().splitlines()[0][:60] or "Career Chat"
    db.commit()

    async def event_stream() -> AsyncGenerator[str]:
        yield _sse_event("tool_status", {"step": "Retrieving career evidence..."})
        cfg = get_settings()
        full_reply = ""
        saved_action = (
            (conv.active_inspector_payload or {}).get("selected_action")
            if isinstance(conv.active_inspector_payload, dict)
            else None
        )
        effective_action = payload.selected_action or saved_action
        if effective_action in {
            "resume_tailoring",
            "company_research",
            "ats_check",
            "interview_prep",
        }:
            intent = effective_action
        else:
            intent = classify_intent_deterministic(payload.content)
        profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == current_user.id))
        default_ver_id = profile.default_resume_version_id if profile else None
        if payload.selected_resume_version_id is not None:
            active_resume = db.scalar(
                select(ResumeVersion).where(
                    ResumeVersion.id == payload.selected_resume_version_id,
                    ResumeVersion.user_id == current_user.id,
                )
            )
        else:
            active_resume = (
                db.scalar(
                    select(ResumeVersion).where(
                        ResumeVersion.id == default_ver_id,
                        ResumeVersion.user_id == current_user.id,
                    )
                )
                if default_ver_id
                else None
            )
        if active_resume is None:
            active_resume = db.scalar(
                select(ResumeVersion)
                .where(ResumeVersion.user_id == current_user.id)
                .order_by(ResumeVersion.created_at.desc())
            )

        evidence_chunks = retrieve_application_evidence(
            db=db,
            user_id=current_user.id,
            query=payload.content[:1000],
            selected_resume_version_id=active_resume.id if active_resume else None,
            application_id=conv.application_id,
            k_per_source=4,
        )
        serialized_evidence = [
            {
                "chunk_id": str(c.chunk_id),
                "source_type": c.source_type,
                "source_id": str(c.source_id),
                "version_id": str(c.version_id) if c.version_id else None,
                "score": round(c.score, 4),
                "content": c.content,
            }
            for c in evidence_chunks
        ]
        if not serialized_evidence and active_resume is not None:
            raw_resume_txt = str(active_resume.extracted_content.get("raw_text", "")).strip()
            if raw_resume_txt:
                serialized_evidence = [
                    {
                        "chunk_id": str(active_resume.id),
                        "source_type": "resume_version",
                        "source_id": str(active_resume.id),
                        "version_id": str(active_resume.id),
                        "score": 1.0,
                        "content": raw_resume_txt[:4000],
                    }
                ]

        attached_texts: list[str] = []
        if payload.attachment_file_ids:
            storage = ObjectStorageService()
            for fid_str in payload.attachment_file_ids[:3]:
                try:
                    fid = UUID(fid_str)
                except ValueError:
                    continue
                up_file = db.scalar(
                    select(UploadedFile).where(
                        UploadedFile.id == fid, UploadedFile.user_id == current_user.id
                    )
                )
                if up_file is not None:
                    try:
                        raw_bytes = storage.get_private_bytes(up_file.object_storage_key)
                        parsed_att = validate_and_parse_universal(raw_bytes, up_file.original_filename)
                        if parsed_att.text.strip():
                            attached_texts.append(
                                f"[Attachment: {up_file.original_filename}]\n{parsed_att.text[:6000]}"
                            )
                            serialized_evidence.append(
                                {
                                    "chunk_id": str(up_file.id),
                                    "source_type": "untrusted_attachment",
                                    "source_id": str(up_file.id),
                                    "version_id": None,
                                    "score": 1.0,
                                    "content": parsed_att.text[:4000],
                                }
                            )
                    except Exception:
                        pass
        combined_attachment_text = "\n\n".join(attached_texts)

        panel_payload: dict[str, Any] = {
            "intent": intent,
            "selected_action": effective_action,
            "retrieved_evidence": serialized_evidence,
        }
        if serialized_evidence:
            yield _sse_event("panel_update", panel_payload)

        try:
            if not has_active_llm_key(cfg):
                key_name = "OPENAI_API_KEY" if cfg.llm_provider == "openai" else "GEMINI_API_KEY"
                full_reply = (
                    f"I received your message. Configure `{key_name}` in `.env` "
                    "to enable live AI responses."
                )
                yield _sse_event("token", {"text": full_reply})
            elif intent == "resume_tailoring":
                # If user has no Master Resume yet but attached a resume file in chat, promote it
                if active_resume is None and payload.attachment_file_ids:
                    storage = ObjectStorageService()
                    for fid_str in payload.attachment_file_ids[:2]:
                        try:
                            up_file = db.scalar(
                                select(UploadedFile).where(
                                    UploadedFile.id == UUID(fid_str),
                                    UploadedFile.user_id == current_user.id,
                                )
                            )
                            if up_file and up_file.original_filename.lower().endswith(
                                (".pdf", ".docx", ".txt")
                            ):
                                raw_b = storage.get_private_bytes(up_file.object_storage_key)
                                active_resume = upload_resume_version(
                                    db=db,
                                    user_id=current_user.id,
                                    filename=up_file.original_filename,
                                    mime_type=up_file.mime_type,
                                    raw_bytes=raw_b,
                                    label="Master Resume",
                                    set_as_default=True,
                                )
                                break
                        except Exception as exc:
                            logger.warning("Auto-promoting attachment to Master Resume failed: %s", exc)

                effective_jd_candidate = payload.content
                if combined_attachment_text:
                    effective_jd_candidate = f"{payload.content}\n\n{combined_attachment_text}"

                if active_resume is None:
                    full_reply = (
                        "I don't see a Master Resume in your account yet. Please upload your "
                        "PDF, DOCX, or TXT resume (using the paperclip icon or Resume Library) "
                        "so I can generate a tailored resume for you."
                    )
                    yield _sse_event("token", {"text": full_reply})
                elif len(effective_jd_candidate.strip()) < 45 and conv.application_id is None:
                    full_reply = (
                        "I have your Master Resume ready (`"
                        f"{active_resume.display_name}"
                        "`). Please paste or attach the target Job Description so I can tailor "
                        "your resume and generate downloadable PDF and DOCX files."
                    )
                    yield _sse_event("token", {"text": full_reply})
                else:
                    yield _sse_event(
                        "tool_status",
                        {"step": "Analyzing job description & rewriting your resume..."},
                    )
                    facts = list(
                        db.scalars(
                            select(ProfileFact).where(
                                ProfileFact.user_id == current_user.id,
                                ProfileFact.verification_status == "verified",
                            )
                        )
                    )
                    serialized_facts = [
                        {"id": str(f.id), "category": f.category, "value": f.structured_value}
                        for f in facts
                    ]
                    resume_text = str(active_resume.extracted_content.get("raw_text", ""))
                    if not serialized_facts and resume_text.strip():
                        serialized_facts = [
                            {
                                "id": str(active_resume.id),
                                "category": "resume_text",
                                "value": {"text": resume_text[:6000]},
                            }
                        ]

                    existing_app: JobApplication | None = None
                    existing_jd: JobDescription | None = None
                    is_followup_refinement = False
                    if conv.application_id is not None:
                        existing_app = db.scalar(
                            select(JobApplication).where(
                                JobApplication.id == conv.application_id,
                                JobApplication.user_id == current_user.id,
                            )
                        )
                        if existing_app is not None:
                            existing_jd = db.scalar(
                                select(JobDescription).where(
                                    JobDescription.application_id == existing_app.id
                                )
                            )
                            lower_msg = payload.content.lower()
                            looks_like_new_jd = bool(combined_attachment_text) or any(
                                kw in lower_msg
                                for kw in (
                                    "job description",
                                    "jd:",
                                    "responsibilities:",
                                    "requirements:",
                                    "is hiring",
                                    "seeking a",
                                    "tailor my resume for",
                                )
                            )
                            is_followup_refinement = (
                                existing_jd is not None
                                and not looks_like_new_jd
                                and len(payload.content.strip()) < 220
                            )

                    app_id = existing_app.id if is_followup_refinement and existing_app else uuid4()
                    thread_id = f"chat-tailor-{app_id}-{uuid4()}"
                    effective_jd_text = payload.content
                    if combined_attachment_text:
                        effective_jd_text = f"{payload.content}\n\n{combined_attachment_text}"
                    graph_input: dict[str, Any] = {
                        "user_id": str(current_user.id),
                        "application_id": str(app_id),
                        "selected_resume_version_id": str(active_resume.id),
                        "jd_text": (
                            existing_jd.original_text
                            if is_followup_refinement and existing_jd
                            else effective_jd_text
                        ),
                        "resume_text": resume_text,
                        "resume_warnings": list(
                            active_resume.extracted_content.get("warnings", [])
                        ),
                        "verified_facts": serialized_facts,
                    }
                    if is_followup_refinement and existing_jd:
                        graph_input["user_feedback"] = payload.content
                        if existing_jd.normalized_requirements:
                            graph_input["jd_analysis"] = existing_jd.normalized_requirements

                    graph = build_application_pack_graph(
                        checkpointer=get_langgraph_checkpointer(),
                        db=db,
                    )
                    result = await asyncio.to_thread(
                        graph.invoke,
                        graph_input,
                        {"configurable": {"thread_id": thread_id}},
                    )

                    jd_info = result.get("jd_analysis", {})
                    company_name = str(jd_info.get("company_name") or "Target Company").strip()
                    role_title = str(jd_info.get("role_title") or "Target Role").strip()

                    # Run live web research for the target company if identified
                    web_hits = []
                    if (
                        not is_followup_refinement
                        and company_name
                        and company_name.lower() != "unknown"
                    ):
                        yield _sse_event(
                            "tool_status",
                            {"step": f"Researching {company_name} on the web..."},
                        )
                        web_hits = await asyncio.to_thread(
                            search_public_web, payload.content, company_name, role_title
                        )

                    # Save or update application, analyses, and specific company-named ResumeVersion
                    try:
                        if is_followup_refinement and existing_app is not None:
                            app_rec = existing_app
                            app_rec.status = "tailored"
                        else:
                            app_rec = JobApplication(
                                id=app_id,
                                user_id=current_user.id,
                                company_name=company_name[:200],
                                role_title=role_title[:200],
                                selected_resume_version_id=active_resume.id,
                                status="tailored",
                            )
                            db.add(app_rec)
                            db.flush()
                            conv.application_id = app_rec.id
                            db.add(
                                JobDescription(
                                    application_id=app_rec.id,
                                    user_id=current_user.id,
                                    original_text=payload.content,
                                    normalized_requirements=jd_info,
                                )
                            )
                        db.add(
                            Analysis(
                                application_id=app_rec.id,
                                user_id=current_user.id,
                                analysis_type="fit_analysis",
                                result=result.get("fit_analysis", {}),
                                evidence={"source": "chat_orchestrator"},
                            )
                        )
                        db.add(
                            Analysis(
                                application_id=app_rec.id,
                                user_id=current_user.id,
                                analysis_type="ats_readiness",
                                result=result.get("ats_report", {}),
                                evidence=result.get("grounding_result", {}),
                            )
                        )
                        draft_payload = result.get("tailored_draft", {})
                        draft_hash = hashlib.sha256(
                            json.dumps(draft_payload, sort_keys=True, ensure_ascii=False).encode(
                                "utf-8"
                            )
                        ).hexdigest()
                        existing_art_ver = (
                            db.scalar(
                                select(func.max(GeneratedArtifact.version_number)).where(
                                    GeneratedArtifact.application_id == app_rec.id,
                                    GeneratedArtifact.artifact_type == "tailored_resume",
                                )
                            )
                            or 0
                        )
                        db.add(
                            GeneratedArtifact(
                                application_id=app_rec.id,
                                user_id=current_user.id,
                                artifact_type="tailored_resume",
                                version_number=existing_art_ver + 1,
                                source_references={
                                    "source_resume_version_id": str(active_resume.id),
                                    "grounding_result": result.get("grounding_result", {}),
                                },
                                content=draft_payload,
                                content_hash=draft_hash,
                                approval_status="approved",
                            )
                        )

                        max_ver = db.scalar(
                            select(func.max(ResumeVersion.version_number)).where(
                                ResumeVersion.document_id == active_resume.document_id
                            )
                        )
                        base_name = build_resume_filename_stem(company_name, role_title)
                        existing_names = {
                            v.display_name
                            for v in db.scalars(
                                select(ResumeVersion).where(
                                    ResumeVersion.user_id == current_user.id
                                )
                            )
                        }
                        unique_name = base_name
                        suffix = 2
                        while unique_name in existing_names:
                            unique_name = f"{base_name}_{suffix}"[:120]
                            suffix += 1

                        new_ver_id = uuid4()
                        sections = extract_full_export_sections(draft_payload)
                        doc_title = (
                            f"{current_user.full_name} — {role_title} ({company_name})"
                            if company_name.lower() != "unknown"
                            else f"{current_user.full_name} — {role_title or 'Resume'}"
                        )
                        storage = ObjectStorageService()
                        format_profile: dict[str, Any] | None = None
                        source_docx_bytes: bytes | None = None
                        if active_resume.object_storage_key:
                            try:
                                src_bytes = storage.get_private_bytes(
                                    active_resume.object_storage_key
                                )
                                src_ft = str(
                                    active_resume.extracted_content.get("file_type", "")
                                ).lower()
                                if src_ft in {"docx", "pdf"}:
                                    format_profile = extract_master_format_profile(
                                        src_bytes, src_ft
                                    )
                                if src_ft == "docx":
                                    source_docx_bytes = src_bytes
                            except Exception:
                                format_profile = None
                                source_docx_bytes = None
                        if sections.get("section_order"):
                            format_profile = dict(format_profile or {})
                            format_profile["section_order"] = sections["section_order"]

                        pdf_bytes = export_resume_to_pdf(
                            doc_title,
                            sections["summary"],
                            sections["skills"],
                            sections["experience_bullets"],
                            sections["project_bullets"],
                            candidate_header=sections["candidate_header"],
                            skill_categories=sections["skill_categories"],
                            education_certifications=sections["education_certifications"],
                            format_profile=format_profile,
                        )
                        if source_docx_bytes is not None:
                            docx_bytes = preserve_docx_formatting(
                                source_docx_bytes,
                                sections["summary"],
                                sections["skills"],
                                sections["experience_bullets"],
                                sections["project_bullets"],
                                skill_categories=sections["skill_categories"],
                            )
                        else:
                            docx_bytes = export_resume_to_docx(
                                doc_title,
                                sections["summary"],
                                sections["skills"],
                                sections["experience_bullets"],
                                sections["project_bullets"],
                                candidate_header=sections["candidate_header"],
                                skill_categories=sections["skill_categories"],
                                education_certifications=sections["education_certifications"],
                                format_profile=format_profile,
                            )
                        if not pdf_bytes.startswith(b"%PDF-") or not docx_bytes.startswith(b"PK\x03\x04"):
                            raise RuntimeError("Generated resume files failed format validation.")

                        pdf_key = f"users/{current_user.id}/tailored/{new_ver_id}.pdf"
                        docx_key = f"users/{current_user.id}/tailored/{new_ver_id}.docx"
                        storage.put_private_bytes(pdf_key, pdf_bytes, "application/pdf")
                        storage.put_private_bytes(
                            docx_key,
                            docx_bytes,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )

                        new_ver = ResumeVersion(
                            id=new_ver_id,
                            document_id=active_resume.document_id,
                            user_id=current_user.id,
                            version_number=(max_ver or 0) + 1,
                            version_type="job_specific",
                            source_resume_version_id=active_resume.id,
                            application_id=app_rec.id,
                            company_name=company_name[:200],
                            role_title=role_title[:200],
                            object_storage_key=pdf_key,
                            extracted_content=draft_payload,
                            content_hash=draft_hash,
                            generation_metadata={
                                "workflow_thread_id": thread_id,
                                "display_name": unique_name,
                                "docx_storage_key": docx_key,
                                "pdf_size_bytes": len(pdf_bytes),
                                "docx_size_bytes": len(docx_bytes),
                            },
                        )
                        db.add(new_ver)
                        db.flush()
                        app_rec.approved_resume_version_id = new_ver.id
                    except Exception:
                        db.rollback()
                        raise

                    try:
                        index_resume_version(db, new_ver)
                    except Exception as idx_exc:
                        logger.warning("Deferred RAG indexing for tailored resume: %s", idx_exc)

                    panel_payload.update(
                        {
                            "application_id": str(app_rec.id),
                            "tailored_resume_version_id": str(new_ver.id),
                            "tailored_resume_display_name": unique_name,
                            "target_company": company_name,
                            "target_role": role_title,
                            "jd_analysis": jd_info,
                            "skill_match": result.get("skill_match", {}),
                            "fit_analysis": result.get("fit_analysis", {}),
                            "tailored_draft": draft_payload,
                            "original_resume_text": resume_text[:3000],
                            "grounding_result": result.get("grounding_result", {}),
                            "ats_report": result.get("ats_report", {}),
                            "quality_report": result.get("quality_report", {}),
                        }
                    )
                    yield _sse_event("panel_update", panel_payload)

                    ats = result.get("ats_report", {})
                    grounding = result.get("grounding_result", {})
                    before_pct = ats.get("before_keyword_coverage_pct")
                    after_pct = ats.get("keyword_coverage_pct", 0)
                    matched_kw = ", ".join(ats.get("matched_keywords", [])) or "None"
                    missing_kw = ", ".join(ats.get("missing_keywords", [])) or "None"
                    ungrounded_list = grounding.get("ungrounded_claims", [])
                    unsupported_text = (
                        "\n".join(f"- {c}" for c in ungrounded_list)
                        if ungrounded_list
                        else "- None detected (all claims grounded in your resume/profile)"
                    )
                    exp_lines = "\n".join(
                        f"- {b.get('claim_text', b)}"
                        for b in draft_payload.get("experience_bullets", [])
                    )
                    proj_lines = "\n".join(
                        f"- {p.get('claim_text', p)}"
                        for p in draft_payload.get("project_bullets", [])
                    )
                    cat_skills = (
                        "\n".join(
                            f"- **{cat}:** {', '.join(items)}"
                            for cat, items in (draft_payload.get("skill_categories") or {}).items()
                            if items
                        )
                        or f"- {', '.join(draft_payload.get('skills', []))}"
                    )
                    edu_lines = "\n".join(
                        f"- {ed}" for ed in draft_payload.get("education_certifications", [])
                    )
                    ba_lines = "\n".join(
                        f"- {item}"
                        for item in (
                            draft_payload.get("before_after_summary")
                            or draft_payload.get("change_log")
                            or []
                        )
                    )
                    web_lines = "\n".join(
                        f"- [{w.title}]({w.url}): {w.snippet[:220]}" for w in web_hits[:3]
                    )

                    before_str = f"{before_pct}%" if before_pct is not None else "N/A"
                    disclaimer = ats.get(
                        "disclaimer", "Estimated indicator only; not an employer ATS score."
                    )
                    parts = [
                        f"### Tailored Resume Saved: **{unique_name}**",
                        f"- **Target Role:** {role_title}\n"
                        + f"- **Target Company:** {company_name}\n"
                        + f"- **Original Estimated JD Match:** {before_str}\n"
                        + f"- **Tailored Estimated JD Match:** {after_pct}%\n"
                        + f"- **Matching Skills:** {matched_kw}\n"
                        + f"- **Missing Skills / Gaps:** {missing_kw}\n"
                        + f"*{disclaimer}*",
                        f"#### Unsupported Claims Check\n{unsupported_text}",
                        f"#### Professional Summary\n{draft_payload.get('summary', '')}",
                        f"#### Technical Skills\n{cat_skills}",
                    ]
                    if exp_lines:
                        parts.append(f"#### Work Experience\n{exp_lines}")
                    if proj_lines:
                        parts.append(f"#### Projects\n{proj_lines}")
                    if edu_lines:
                        parts.append(f"#### Education & Certifications\n{edu_lines}")
                    if ba_lines:
                        parts.append(f"#### Important Modifications Made\n{ba_lines}")
                    if web_lines:
                        parts.append(f"#### Web Research ({company_name})\n{web_lines}")

                    full_reply = "\n\n".join(parts)
                    yield _sse_event("token", {"text": full_reply})
            else:
                # Load recent conversation history for multi-turn memory
                prior_msgs = list(
                    db.scalars(
                        select(ChatMessage)
                        .where(
                            ChatMessage.conversation_id == conv.id,
                            ChatMessage.user_id == current_user.id,
                            ChatMessage.id != user_msg.id,
                        )
                        .order_by(ChatMessage.created_at.desc())
                        .limit(6)
                    )
                )
                history_payload = [
                    {"role": m.role, "content": m.content_markdown[:1500]}
                    for m in reversed(prior_msgs)
                ]

                # Build structured career & application context
                all_facts = list(
                    db.scalars(select(ProfileFact).where(ProfileFact.user_id == current_user.id))
                )
                verified_facts_summary = [
                    {"category": f.category, "value": f.structured_value}
                    for f in all_facts
                    if f.verification_status == "verified"
                ]
                unverified_facts_summary = [
                    {"category": f.category, "value": f.structured_value}
                    for f in all_facts
                    if f.verification_status != "verified"
                ]

                career_context: dict[str, Any] = {
                    "has_active_resume": active_resume is not None,
                    "active_resume_name": (active_resume.display_name if active_resume else None),
                    "profile_summary": profile.summary if profile else "",
                    "verified_skills": [
                        f["value"].get("name", f["value"])
                        for f in verified_facts_summary
                        if f["category"] == "skill"
                    ],
                    "verified_facts": verified_facts_summary[:20],
                    "self_reported_unverified_facts": unverified_facts_summary[:10],
                }

                if conv.application_id is not None:
                    active_app = db.scalar(
                        select(JobApplication).where(
                            JobApplication.id == conv.application_id,
                            JobApplication.user_id == current_user.id,
                        )
                    )
                    active_jd = db.scalar(
                        select(JobDescription).where(
                            JobDescription.application_id == conv.application_id,
                            JobDescription.user_id == current_user.id,
                        )
                    )
                    if active_app is not None:
                        career_context["active_application"] = {
                            "company_name": active_app.company_name,
                            "role_title": active_app.role_title,
                            "status": active_app.status,
                            "jd_requirements": (
                                active_jd.normalized_requirements if active_jd else {}
                            ),
                        }
                        if active_jd and active_jd.normalized_requirements:
                            panel_payload["jd_analysis"] = active_jd.normalized_requirements

                # Deterministic checks by intent
                if intent in {"career_progress", "skill_roadmap", "skill_gap"}:
                    progress_metrics = compute_career_progress_metrics(db, current_user.id)
                    career_context["deterministic_progress_metrics"] = progress_metrics
                    panel_payload["career_progress"] = {"metrics": progress_metrics}

                if intent in {"resume_analysis", "ats_check"} and (
                    active_resume is not None or combined_attachment_text.strip()
                ):
                    if combined_attachment_text.strip():
                        raw_txt = combined_attachment_text.strip()
                        jd_for_ats = payload.content.strip() if len(payload.content.strip()) > 60 else ""
                    else:
                        assert active_resume is not None
                        raw_txt = str(active_resume.extracted_content.get("raw_text", ""))
                        if not raw_txt and active_resume.extracted_content.get("summary"):
                            raw_txt = str(active_resume.extracted_content.get("summary", ""))
                        jd_for_ats = payload.content.strip() if len(payload.content.strip()) > 80 else ""
                    ats_req_skills = (
                        [
                            w.strip(",.()")
                            for w in jd_for_ats.split()
                            if len(w.strip(",.()")) >= 3 and w[0].isupper()
                        ][:15]
                        if jd_for_ats
                        else []
                    )
                    ats_check = evaluate_ats_readiness(
                        resume_text=raw_txt,
                        required_skills=ats_req_skills,
                        parser_warnings=list(
                            active_resume.extracted_content.get("warnings", [])
                            if active_resume
                            else []
                        ),
                    )
                    checks_list = [
                        {
                            "check_name": c.check_name,
                            "status": c.status,
                            "detail": c.detail,
                            "recommendation": c.recommendation,
                        }
                        for c in ats_check.checks
                    ]
                    career_context["deterministic_resume_checks"] = checks_list
                    panel_payload["ats_report"] = {
                        "keyword_coverage_pct": ats_check.keyword_coverage_pct,
                        "matched_keywords": ats_check.matched_keywords,
                        "missing_keywords": ats_check.missing_keywords,
                        "checks": checks_list,
                        "disclaimer": ats_check.disclaimer,
                    }
                    yield _sse_event("panel_update", panel_payload)

                needs_clarif, clarif_msg = assess_context_completeness(
                    intent, career_context, serialized_evidence
                )
                if needs_clarif:
                    full_reply = clarif_msg
                    yield _sse_event("token", {"text": full_reply})
                elif intent == "interview_prep":
                    from app.ai.prompts.interview_and_docs import (
                        RESUME_INTERVIEW_PREP_PROMPT,
                        InterviewPackOutput,
                    )
                    from app.models.application import InterviewPrepSession, InterviewQuestion
                    from app.tools.document_exporter import export_interview_prep_to_pdf

                    prep_resume_text = combined_attachment_text.strip()
                    prep_ref = "Uploaded Resume"
                    prep_source = "external_upload"
                    prep_ver_id = None
                    if not prep_resume_text and active_resume is not None:
                        ec = active_resume.extracted_content or {}
                        prep_resume_text = str(ec.get("raw_text") or ec.get("summary") or "").strip()
                        prep_ref = active_resume.display_name
                        prep_source = "existing"
                        prep_ver_id = active_resume.id

                    if not prep_resume_text:
                        full_reply = (
                            "Select your resume or upload an external PDF/DOCX resume to generate "
                            "interview preparation."
                        )
                        yield _sse_event("token", {"text": full_reply})
                    else:
                        yield _sse_event(
                            "tool_status",
                            {"step": "Analyzing resume & generating Q&As + PDF..."},
                        )
                        InterviewPrepSession.__table__.create(bind=db.get_bind(), checkfirst=True)
                        prep_llm = get_chat_model(tier="reasoning", settings=cfg).with_structured_output(
                            InterviewPackOutput
                        )
                        pack = (RESUME_INTERVIEW_PREP_PROMPT | prep_llm).invoke(
                            {
                                "resume_reference": prep_ref,
                                "max_questions": 8,
                                "career_profile_json": json.dumps(career_context, ensure_ascii=False),
                                "resume_text": prep_resume_text[:10000],
                            }
                        )
                        sess_id = uuid4()
                        q_ids: list[str] = []
                        serialized_qs: list[dict[str, Any]] = []
                        for q in pack.questions:
                            detailed = q.detailed_explanation or q.answer_framework or q.one_line_answer
                            spoken = q.interview_ready_response or detailed or q.one_line_answer
                            q_row = InterviewQuestion(
                                application_id=None,
                                user_id=current_user.id,
                                topic=q.topic or q.category.replace("_", " ").title(),
                                category=q.category,
                                difficulty=q.difficulty,
                                priority=q.priority,
                                question_text=q.question_text,
                                answer_framework={
                                    "prep_session_id": str(sess_id),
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
                            db.add(q_row)
                            db.flush()
                            q_ids.append(str(q_row.id))
                            serialized_qs.append(
                                {
                                    "id": str(q_row.id),
                                    "topic": q_row.topic,
                                    "category": q_row.category,
                                    "difficulty": q_row.difficulty,
                                    "priority": q_row.priority,
                                    "question_text": q_row.question_text,
                                    "answer_framework": q_row.answer_framework,
                                }
                            )
                        pdf_bytes = export_interview_prep_to_pdf(
                            f"NEXORA AI — Interview Preparation ({prep_ref})",
                            serialized_qs,
                        )
                        pdf_key = f"users/{current_user.id}/interview-prep/{sess_id}.pdf"
                        ObjectStorageService().put_private_bytes(pdf_key, pdf_bytes, "application/pdf")
                        prep_sess = InterviewPrepSession(
                            id=sess_id,
                            user_id=current_user.id,
                            resume_version_id=prep_ver_id,
                            resume_reference=prep_ref[:255],
                            source_type=prep_source,
                            resume_hash=hashlib.sha256(prep_resume_text.encode("utf-8")).hexdigest(),
                            study_focus=pack.study_focus,
                            question_ids=q_ids,
                            pdf_storage_key=pdf_key,
                        )
                        db.add(prep_sess)
                        db.flush()
                        panel_payload["interview_prep_session_id"] = str(sess_id)
                        panel_payload["interview_prep_resume_ref"] = prep_ref
                        yield _sse_event("panel_update", panel_payload)

                        lines = [
                            f"### Interview Preparation Generated ({prep_ref})",
                            f"Created **{len(serialized_qs)} personalized questions & answers** and saved your downloadable PDF.",
                            "",
                        ]
                        for idx, q in enumerate(serialized_qs[:5], start=1):
                            ans = q["answer_framework"].get("interview_ready_response") or q["answer_framework"].get("one_line_answer") or ""
                            lines.append(f"**{idx}. [{q['category'].replace('_', ' ').title()}] {q['question_text']}**")
                            if ans:
                                lines.append(f"> {ans}")
                            lines.append("")
                        if len(serialized_qs) > 5:
                            lines.append(f"_All {len(serialized_qs)} questions & full explanations are included in your PDF and Interview Preparation History._")
                        full_reply = "\n".join(lines)
                        yield _sse_event("token", {"text": full_reply})
                elif intent == "company_research":
                    yield _sse_event(
                        "tool_status", {"step": "Researching company & role with live web sources..."}
                    )
                    # Extract company & optional role cleanly
                    q_text = payload.content.strip()
                    comp_match = re.search(
                        r"(?:about|research|analyze)\s+([A-Z][A-Za-z0-9&.\- ]{1,40}?)(?:\s+for\s+|\s+hiring|\s*[?.!,]|$)",
                        q_text,
                        re.I,
                    )
                    role_match = re.search(
                        r"(?:for\s+(?:an?|the)\s+|as\s+(?:an?|the)\s+)([A-Za-z0-9 /+\-]{2,50}?)(?:\s+role|\s+position|[?.!,]|$)",
                        q_text,
                        re.I,
                    )
                    target_comp = (
                        comp_match.group(1).strip()
                        if comp_match
                        else q_text[:60]
                    )
                    target_role = role_match.group(1).strip() if role_match else ""

                    hits = await asyncio.to_thread(search_company_sources, target_comp, target_role)
                    sources_payload = [
                        {
                            "title": h.title,
                            "url": h.url,
                            "published_date": h.published_date,
                            "retrieved_at": h.retrieved_at,
                            "excerpt": h.snippet,
                        }
                        for h in hits
                    ]
                    if sources_payload:
                        panel_payload["web_sources"] = sources_payload
                        yield _sse_event("panel_update", panel_payload)

                    research_llm = get_chat_model(tier="reasoning", settings=cfg).with_structured_output(
                        CompanyResearchReport
                    )
                    report: CompanyResearchReport = await asyncio.to_thread(
                        (COMPANY_RESEARCH_PROMPT | research_llm).invoke,
                        {
                            "company_name": target_comp,
                            "role_title": target_role or "Engineering / Technical Roles",
                            "jd_text": q_text,
                            "sources_json": json.dumps(sources_payload),
                        },
                    )
                    sources_md = "\n".join(
                        f"- [{s.title or s.url}]({s.url})"
                        + (f" ({s.published_date})" if s.published_date else "")
                        for s in report.verified_sources
                    ) or "- No live external sources retrieved (configure `TAVILY_API_KEY` for broader web citations)."
                    full_reply = (
                        f"### Company Research: {target_comp}"
                        + (f" — {target_role}" if target_role else "")
                        + f"\n\n**Overview**\n{report.company_overview}\n\n"
                        + (
                            "**Products & Services**\n"
                            + "\n".join(f"- {p}" for p in report.products_and_services)
                            + "\n\n"
                            if report.products_and_services
                            else ""
                        )
                        + (
                            "**Technology & Engineering Environment**\n"
                            + "\n".join(f"- {t}" for t in report.technology_and_engineering)
                            + "\n\n"
                            if report.technology_and_engineering
                            else ""
                        )
                        + (
                            "**Role Expectations & Technical Skills**\n"
                            + "\n".join(f"- {r}" for r in report.role_specific_insights)
                            + "\n\n"
                            if report.role_specific_insights
                            else ""
                        )
                        + (
                            "**Interview Preparation Insights**\n"
                            + "\n".join(f"- {i}" for i in report.interview_prep_insights)
                            + "\n\n"
                            if report.interview_prep_insights
                            else ""
                        )
                        + (
                            f"**Culture & Public Information**\n{report.culture_and_public_info}\n\n"
                            if report.culture_and_public_info
                            else ""
                        )
                        + f"**Verified Sources & Citations**\n{sources_md}"
                    )
                    yield _sse_event("token", {"text": full_reply})
                else:
                    web_context: list[dict[str, Any]] = []
                    if intent == "company_research" or "http" in payload.content.lower():
                        yield _sse_event(
                            "tool_status", {"step": "Searching live public web sources..."}
                        )
                        urls = re.findall(r"https://[^\s)>\"]+", payload.content)
                        for url in urls[:2]:
                            try:
                                fetched = await asyncio.to_thread(safe_fetch_page_text, url)
                                web_context.append(
                                    {
                                        "title": fetched.title,
                                        "url": fetched.url,
                                        "snippet": fetched.text_excerpt[:1500],
                                        "retrieved_at": fetched.retrieved_at,
                                    }
                                )
                            except SSRFBlockedError:
                                pass
                        web_hits = await asyncio.to_thread(search_public_web, payload.content)
                        for hit in web_hits:
                            web_context.append(
                                {
                                    "title": hit.title,
                                    "url": hit.url,
                                    "snippet": hit.snippet,
                                    "published_date": hit.published_date,
                                }
                            )
                        if web_context:
                            panel_payload["web_sources"] = web_context
                            yield _sse_event("panel_update", panel_payload)

                    yield _sse_event(
                        "tool_status", {"step": "Generating evidence-grounded response..."}
                    )
                    model_tier = select_model_tier_for_intent(intent)
                    llm = get_chat_model(tier=model_tier, settings=cfg)
                    combined_evidence = list(serialized_evidence)
                    if web_context:
                        combined_evidence.append(
                            {"source_type": "public_web_research", "sources": web_context}
                        )
                    prompt_msgs = ORCHESTRATOR_SYNTHESIS_PROMPT.format_messages(
                        intent=intent,
                        career_context_json=json.dumps(career_context, ensure_ascii=False),
                        history_json=json.dumps(history_payload, ensure_ascii=False),
                        evidence_json=json.dumps(combined_evidence, ensure_ascii=False),
                        user_message=payload.content,
                    )
                    async for chunk in llm.astream(prompt_msgs):
                        text = extract_text_from_message(chunk)
                        if text:
                            full_reply += text
                            yield _sse_event("token", {"text": text})

            assistant_msg = ChatMessage(
                conversation_id=conv.id,
                user_id=current_user.id,
                role="assistant",
                content_markdown=full_reply,
                panel_payload=panel_payload if panel_payload else None,
            )
            if panel_payload:
                conv.active_inspector_payload = panel_payload
            db.add(assistant_msg)
            db.commit()
            db.refresh(assistant_msg)
            yield _sse_event("done", {"message_id": str(assistant_msg.id)})
        except Exception as exc:
            logger.exception("Chat stream error on conversation %s: %s", conv.id, exc)
            _status_code, detail = classify_llm_error(exc, cfg.llm_provider)
            yield _sse_event("error", {"detail": detail})

    return StreamingResponse(event_stream(), media_type="text/event-stream")
