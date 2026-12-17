"""Application Pack workflow orchestration service (Analyze, Approve, Save Immutable Version)."""

import hashlib
import json
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.checkpointer import get_langgraph_checkpointer
from app.ai.graphs.application_graph import build_application_pack_graph
from app.core.permissions import assert_record_ownership
from app.models.application import (
    Analysis,
    ApplicationActivity,
    GeneratedArtifact,
    JobApplication,
    JobDescription,
)
from app.models.career import ProfileFact, ResumeVersion
from app.models.conversation import WorkflowRun


def _get_checkpointer():
    return get_langgraph_checkpointer()


def _hash_json(data: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def run_application_analysis_workflow(
    db: Session,
    user_id: UUID,
    application_id: UUID,
    fast_llm: Any | None = None,
    reasoning_llm: Any | None = None,
) -> dict[str, Any]:
    """Run JD analysis, fit analysis, resume tailoring, claim grounding, and ATS checks."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, user_id)

    jd = db.scalar(select(JobDescription).where(JobDescription.application_id == application_id))
    resume_ver = db.scalar(
        select(ResumeVersion).where(ResumeVersion.id == app_record.selected_resume_version_id)
    )
    if jd is None or resume_ver is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Application is missing job description or selected resume.",
        )

    facts = list(
        db.scalars(
            select(ProfileFact).where(
                ProfileFact.user_id == user_id,
                ProfileFact.verification_status == "verified",
            )
        )
    )
    serialized_facts = [
        {"id": str(f.id), "category": f.category, "value": f.structured_value} for f in facts
    ]

    thread_id = f"app-{application_id}-{uuid4()}"
    graph = build_application_pack_graph(
        fast_llm=fast_llm,
        reasoning_llm=reasoning_llm,
        checkpointer=_get_checkpointer(),
        db=db,
    )
    try:
        result = graph.invoke(
            {
                "user_id": str(user_id),
                "application_id": str(application_id),
                "selected_resume_version_id": str(resume_ver.id),
                "jd_text": jd.original_text,
                "resume_text": str(resume_ver.extracted_content.get("raw_text", "")),
                "resume_warnings": list(resume_ver.extracted_content.get("warnings", [])),
                "verified_facts": serialized_facts,
            },
            config={"configurable": {"thread_id": thread_id}},
        )

        jd.normalized_requirements = result["jd_analysis"]
        db.add(
            Analysis(
                application_id=application_id,
                user_id=user_id,
                analysis_type="fit_analysis",
                result=result["fit_analysis"],
                evidence={"verified_fact_count": len(serialized_facts)},
            )
        )
        db.add(
            Analysis(
                application_id=application_id,
                user_id=user_id,
                analysis_type="ats_readiness",
                result=result["ats_report"],
                evidence=result["grounding_result"],
            )
        )

        draft_payload = result["tailored_draft"]
        artifact = GeneratedArtifact(
            application_id=application_id,
            user_id=user_id,
            artifact_type="tailored_resume",
            version_number=1,
            source_references={
                "source_resume_version_id": str(resume_ver.id),
                "grounding_result": result["grounding_result"],
            },
            content=draft_payload,
            content_hash=_hash_json(draft_payload),
            approval_status="draft",
        )
        db.add(artifact)
        db.add(
            WorkflowRun(
                user_id=user_id,
                application_id=application_id,
                workflow_name="application_pack",
                langgraph_thread_id=thread_id,
                status="waiting_approval",
                current_step="human_approval",
            )
        )
        db.add(
            ApplicationActivity(
                application_id=application_id,
                user_id=user_id,
                activity_type="application_analyzed",
                safe_metadata={
                    "grounding_valid": result["grounding_result"]["is_valid"],
                    "ats_keyword_coverage_pct": result["ats_report"]["keyword_coverage_pct"],
                },
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "thread_id": thread_id,
        "retrieved_evidence": result.get("retrieved_evidence", []),
        "parsed_resume": result.get("parsed_resume", {}),
        "jd_analysis": result["jd_analysis"],
        "skill_match": result.get("skill_match", {}),
        "fit_analysis": result["fit_analysis"],
        "tailored_draft": result["tailored_draft"],
        "grounding_result": result["grounding_result"],
        "ats_report": result["ats_report"],
        "quality_report": result.get("quality_report", {}),
        "status": "waiting_approval",
    }


def approve_tailored_resume_workflow(
    db: Session,
    user_id: UUID,
    application_id: UUID,
    approved: bool = True,
) -> ResumeVersion | None:
    """Resume HITL LangGraph gate and save an immutable job_specific ResumeVersion if approved."""
    app_record = db.scalar(select(JobApplication).where(JobApplication.id == application_id))
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_record_ownership(app_record.user_id, user_id)

    wf = db.scalar(
        select(WorkflowRun)
        .where(
            WorkflowRun.application_id == application_id,
            WorkflowRun.user_id == user_id,
            WorkflowRun.workflow_name == "application_pack",
        )
        .order_by(WorkflowRun.created_at.desc())
    )
    if wf is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No pending analysis workflow found for this application.",
        )

    graph = build_application_pack_graph(checkpointer=_get_checkpointer())
    graph.invoke(
        Command(resume={"approved": approved}),
        config={"configurable": {"thread_id": wf.langgraph_thread_id}},
    )

    if not approved:
        wf.status = "cancelled"
        wf.current_step = "rejected"
        db.commit()
        return None

    source_ver = db.scalar(
        select(ResumeVersion).where(ResumeVersion.id == app_record.selected_resume_version_id)
    )
    draft_artifact = db.scalar(
        select(GeneratedArtifact)
        .where(
            GeneratedArtifact.application_id == application_id,
            GeneratedArtifact.artifact_type == "tailored_resume",
        )
        .order_by(GeneratedArtifact.version_number.desc())
    )
    if source_ver is None or draft_artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft artifact missing.")

    from sqlalchemy import func
    from app.tools.document_exporter import build_resume_filename_stem

    max_ver = db.scalar(
        select(func.max(ResumeVersion.version_number)).where(
            ResumeVersion.document_id == source_ver.document_id
        )
    )
    base_tailored_name = build_resume_filename_stem(
        app_record.company_name or "", app_record.role_title or ""
    )
    existing_names = {
        v.display_name
        for v in db.scalars(select(ResumeVersion).where(ResumeVersion.user_id == user_id))
    }
    unique_tailored_name = base_tailored_name
    suffix = 2
    while unique_tailored_name in existing_names:
        unique_tailored_name = f"{base_tailored_name}_{suffix}"[:120]
        suffix += 1

    new_version = ResumeVersion(
        document_id=source_ver.document_id,
        user_id=user_id,
        version_number=(max_ver or 0) + 1,
        version_type="job_specific",
        source_resume_version_id=source_ver.id,
        application_id=application_id,
        company_name=app_record.company_name,
        role_title=app_record.role_title,
        extracted_content=draft_artifact.content,
        content_hash=_hash_json(draft_artifact.content),
        generation_metadata={
            "workflow_thread_id": wf.langgraph_thread_id,
            "display_name": unique_tailored_name,
        },
    )
    db.add(new_version)
    db.flush()

    draft_artifact.approval_status = "approved"
    app_record.approved_resume_version_id = new_version.id
    wf.status = "completed"
    wf.current_step = "approved"
    db.add(
        ApplicationActivity(
            application_id=application_id,
            user_id=user_id,
            activity_type="tailored_resume_approved",
            safe_metadata={"resume_version_id": str(new_version.id)},
        )
    )
    db.commit()
    db.refresh(new_version)
    return new_version
