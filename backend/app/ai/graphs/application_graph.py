"""LangGraph 10-Stage Application Pack & Resume Tailoring Workflow."""

import json
import logging
import re
from typing import Any, TypedDict
from uuid import UUID

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.ai.prompts import (
    FIT_ANALYSIS_PROMPT,
    JD_ANALYSIS_PROMPT,
    RESUME_OPTIMIZATION_PROMPT,
    RESUME_PARSING_PROMPT,
)
from app.ai.providers import get_chat_model
from app.ai.schemas import (
    FitAnalysisOutput,
    JDAnalysisOutput,
    ParsedResumeOutput,
    TailoredResumeDraft,
)
from app.services.ats_readiness_engine import (
    ATSReadinessReport,
    compute_skill_match,
    evaluate_ats_readiness,
    evaluate_resume_quality,
    sanitize_and_prioritize_skills,
)
from app.services.claim_grounding_validator import (
    GroundingValidationResult,
    validate_claim_grounding,
)
from app.services.rag_indexing_service import retrieve_application_evidence

logger = logging.getLogger("career_agent")


class ApplicationGraphState(TypedDict, total=False):
    """Shared typed state for the 10-stage Resume Tailoring LangGraph workflow."""

    user_id: str
    application_id: str
    selected_resume_version_id: str
    jd_text: str
    resume_text: str
    resume_warnings: list[str]
    user_feedback: str
    verified_facts: list[dict[str, Any]]
    retrieved_evidence: list[dict[str, Any]]
    parsed_resume: dict[str, Any]
    jd_analysis: dict[str, Any]
    skill_match: dict[str, Any]
    fit_analysis: dict[str, Any]
    tailored_draft: dict[str, Any]
    grounding_result: dict[str, Any]
    ats_report: dict[str, Any]
    quality_report: dict[str, Any]
    fabricated_skills_removed: list[str]
    repair_instructions: str
    retry_count: int
    user_approved: bool
    current_step: str
    error: str | None


def _invoke_with_retry(chain: Any, payload: dict[str, Any], max_retries: int = 1) -> Any:
    """Invoke a structured LangChain runnable with bounded retry on invalid output."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return chain.invoke(payload)
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Structured LLM call failed (attempt %d/%d): %s", attempt + 1, max_retries + 1, exc
            )
    assert last_exc is not None
    raise last_exc


def _deterministic_parse_resume_fallback(resume_text: str) -> dict[str, Any]:
    """Deterministic fallback parser when LLM parsing is unavailable or fails."""
    lines = [ln.strip() for ln in resume_text.splitlines() if ln.strip()]
    header = lines[0] if lines else ""
    skills = re.findall(
        r"\b(?:Python|Java|TypeScript|JavaScript|Go|Rust|C\+\+|SQL|PostgreSQL|MySQL|MongoDB|"
        r"Redis|FastAPI|Django|Flask|React|Next\.js|Node\.js|Docker|Kubernetes|AWS|GCP|Azure|"
        r"LangGraph|LangChain|PyTorch|TensorFlow|Git|CI/CD|Linux|Terraform|GraphQL|REST)\b",
        resume_text,
        flags=re.IGNORECASE,
    )
    dedup_skills = list(dict.fromkeys(skills))
    return ParsedResumeOutput(
        candidate_header=header,
        summary=" ".join(lines[1:3]) if len(lines) > 1 else "",
        technical_skills=dedup_skills,
    ).model_dump()


def _effective_verified_facts(state: ApplicationGraphState) -> list[dict[str, Any]]:
    """Ensure verified_facts always has resume text evidence if ProfileFacts are empty."""
    facts = list(state.get("verified_facts", []))
    resume_text = state.get("resume_text", "").strip()
    if not facts and resume_text:
        fallback_id = state.get("selected_resume_version_id") or "resume-raw"
        facts.append(
            {
                "id": str(fallback_id),
                "category": "resume_text",
                "value": {"text": resume_text[:8000]},
            }
        )
    return facts


def build_application_pack_graph(
    fast_llm: Any | None = None,
    reasoning_llm: Any | None = None,
    checkpointer: Any | None = None,
    db: Session | None = None,
    embeddings_model: Any | None = None,
):
    """Build and compile the 10-stage LangGraph Resume Tailoring & Application workflow."""

    def _get_fast():
        return fast_llm or get_chat_model(tier="fast")

    def _get_reasoning():
        return reasoning_llm or get_chat_model(tier="reasoning")

    # Stage 1: Resume Parsing Node
    def resume_parsing_node(state: ApplicationGraphState) -> dict[str, Any]:
        if state.get("parsed_resume"):
            return {"current_step": "resume_parsed"}
        resume_text = state.get("resume_text", "")
        if not resume_text.strip():
            return {
                "parsed_resume": ParsedResumeOutput().model_dump(),
                "current_step": "resume_parsed",
            }
        try:
            structured_llm = _get_fast().with_structured_output(ParsedResumeOutput)
            chain = RESUME_PARSING_PROMPT | structured_llm
            parsed: ParsedResumeOutput = _invoke_with_retry(chain, {"resume_text": resume_text})
            return {"parsed_resume": parsed.model_dump(), "current_step": "resume_parsed"}
        except Exception as exc:
            logger.warning("Resume parsing LLM failed, using deterministic fallback: %s", exc)
            return {
                "parsed_resume": _deterministic_parse_resume_fallback(resume_text),
                "current_step": "resume_parsed",
            }

    # Stage 2: JD Analysis Node
    def jd_analysis_node(state: ApplicationGraphState) -> dict[str, Any]:
        if state.get("jd_analysis"):
            return {"current_step": "jd_analyzed"}
        structured_llm = _get_fast().with_structured_output(JDAnalysisOutput)
        chain = JD_ANALYSIS_PROMPT | structured_llm
        result: JDAnalysisOutput = _invoke_with_retry(chain, {"jd_text": state["jd_text"]})
        return {"jd_analysis": result.model_dump(), "current_step": "jd_analyzed"}

    # Stage 3: Career Evidence Retrieval Node
    def rag_retrieval_node(state: ApplicationGraphState) -> dict[str, Any]:
        facts = _effective_verified_facts(state)
        existing = state.get("retrieved_evidence")
        if existing:
            return {
                "verified_facts": facts,
                "retrieved_evidence": existing,
                "current_step": "evidence_retrieved",
            }
        if db is None:
            return {
                "verified_facts": facts,
                "retrieved_evidence": [],
                "current_step": "evidence_retrieved",
            }

        ver_id_str = state.get("selected_resume_version_id")
        chunks = retrieve_application_evidence(
            db=db,
            user_id=UUID(state["user_id"]),
            query=state["jd_text"][:1500],
            selected_resume_version_id=UUID(ver_id_str) if ver_id_str else None,
            embeddings_model=embeddings_model,
            k_per_source=5,
        )
        serialized = [
            {
                "chunk_id": str(c.chunk_id),
                "source_type": c.source_type,
                "source_id": str(c.source_id),
                "version_id": str(c.version_id) if c.version_id else None,
                "score": round(c.score, 4),
                "content": c.content,
            }
            for c in chunks
        ]
        return {
            "verified_facts": facts,
            "retrieved_evidence": serialized,
            "current_step": "evidence_retrieved",
        }

    # Stage 4: Skill Matching Node (Deterministic)
    def skill_matching_node(state: ApplicationGraphState) -> dict[str, Any]:
        match_result = compute_skill_match(
            parsed_resume=state.get("parsed_resume", {}),
            jd_analysis=state.get("jd_analysis", {}),
            resume_text=state.get("resume_text", ""),
        )
        return {"skill_match": match_result, "current_step": "skills_matched"}

    # Stage 5: Resume Gap Analysis Node
    def fit_analysis_node(state: ApplicationGraphState) -> dict[str, Any]:
        if state.get("fit_analysis") and not state.get("user_feedback"):
            return {"current_step": "fit_analyzed"}
        structured_llm = _get_reasoning().with_structured_output(FitAnalysisOutput)
        chain = FIT_ANALYSIS_PROMPT | structured_llm
        facts_with_rag = list(_effective_verified_facts(state))
        for ev in state.get("retrieved_evidence", []):
            facts_with_rag.append(
                {
                    "id": ev["chunk_id"],
                    "category": f"rag_{ev['source_type']}",
                    "value": ev["content"],
                }
            )
        result: FitAnalysisOutput = _invoke_with_retry(
            chain,
            {
                "jd_json": json.dumps(state["jd_analysis"]),
                "facts_json": json.dumps(facts_with_rag),
                "resume_text": state["resume_text"],
            },
        )
        return {"fit_analysis": result.model_dump(), "current_step": "fit_analyzed"}

    # Stage 6: Resume Tailoring Node
    def resume_optimization_node(state: ApplicationGraphState) -> dict[str, Any]:
        structured_llm = _get_reasoning().with_structured_output(TailoredResumeDraft)
        chain = RESUME_OPTIMIZATION_PROMPT | structured_llm
        facts_with_rag = list(_effective_verified_facts(state))
        for ev in state.get("retrieved_evidence", []):
            facts_with_rag.append(
                {
                    "id": ev["chunk_id"],
                    "category": f"rag_{ev['source_type']}",
                    "value": ev["content"],
                }
            )
        fit_with_skills = {
            "fit_analysis": state.get("fit_analysis", {}),
            "skill_match": state.get("skill_match", {}),
        }
        draft: TailoredResumeDraft = _invoke_with_retry(
            chain,
            {
                "jd_json": json.dumps(state["jd_analysis"]),
                "parsed_resume_json": json.dumps(state.get("parsed_resume", {})),
                "fit_json": json.dumps(fit_with_skills),
                "facts_json": json.dumps(facts_with_rag),
                "user_feedback": state.get("user_feedback", "") or "None",
                "repair_instructions": state.get("repair_instructions", "") or "None",
                "resume_text": state["resume_text"],
            },
        )
        return {
            "tailored_draft": draft.model_dump(),
            "retry_count": state.get("retry_count", 0)
            + (1 if state.get("repair_instructions") else 0),
            "current_step": "draft_generated",
        }

    # Stage 7: Claim Grounding Validation Node (Deterministic)
    def claim_validation_node(state: ApplicationGraphState) -> dict[str, Any]:
        facts = _effective_verified_facts(state)
        draft = TailoredResumeDraft.model_validate(state["tailored_draft"])
        verified_ids = {str(f["id"]) for f in facts if "id" in f}
        chunk_ids = {
            str(ev["chunk_id"]) for ev in state.get("retrieved_evidence", []) if "chunk_id" in ev
        }
        evidence_text_map: dict[str, str] = {
            str(f["id"]): json.dumps(f.get("value", "")) for f in facts if "id" in f
        }
        for ev in state.get("retrieved_evidence", []):
            if "chunk_id" in ev:
                evidence_text_map[str(ev["chunk_id"])] = str(ev.get("content", ""))

        validation: GroundingValidationResult = validate_claim_grounding(
            draft,
            verified_fact_ids=verified_ids,
            retrieved_chunk_ids=chunk_ids,
            evidence_text_map=evidence_text_map,
        )
        return {
            "grounding_result": {
                "is_valid": validation.is_valid,
                "grounded_claim_count": validation.grounded_claim_count,
                "total_claim_count": validation.total_claim_count,
                "ungrounded_claims": validation.ungrounded_claims,
                "invalid_fact_ids": validation.invalid_fact_ids,
                "claim_to_source_map": validation.claim_to_source_map,
            },
            "current_step": "claims_validated",
        }

    # Stage 8: ATS Optimization Node (Deterministic)
    def ats_optimization_node(state: ApplicationGraphState) -> dict[str, Any]:
        facts = _effective_verified_facts(state)
        allowed_corpus = "\n".join(
            [
                state.get("resume_text", ""),
                *[json.dumps(f.get("value", "")) for f in facts],
                *[str(ev.get("content", "")) for ev in state.get("retrieved_evidence", [])],
            ]
        )
        draft_dict, removed_fabricated = sanitize_and_prioritize_skills(
            dict(state["tailored_draft"]),
            allowed_corpus=allowed_corpus,
            jd_analysis=state.get("jd_analysis", {}),
        )
        draft = TailoredResumeDraft.model_validate(draft_dict)

        categorized_skills = [
            f"{cat}: {', '.join(items)}" for cat, items in draft.skill_categories.items() if items
        ]
        rendered_text = "\n".join(
            [
                draft.candidate_header,
                draft.summary,
                "Skills: " + ", ".join(draft.skills),
                *categorized_skills,
                "Experience",
                *[b.claim_text for b in draft.experience_bullets],
                "Projects",
                *[p.claim_text for p in draft.project_bullets],
                "Education & Certifications",
                *draft.education_certifications,
            ]
        )
        jd_info = state.get("jd_analysis", {})
        required_skills = jd_info.get("required_skills", [])
        preferred_skills = jd_info.get("preferred_skills", [])
        ats_keywords = jd_info.get("ats_keywords", [])

        before_report: ATSReadinessReport = evaluate_ats_readiness(
            resume_text=state.get("resume_text", ""),
            required_skills=required_skills,
            parser_warnings=state.get("resume_warnings"),
            preferred_skills=preferred_skills,
            ats_keywords=ats_keywords,
        )
        report: ATSReadinessReport = evaluate_ats_readiness(
            resume_text=rendered_text,
            required_skills=required_skills,
            parser_warnings=[],
            preferred_skills=preferred_skills,
            ats_keywords=ats_keywords,
        )

        grounding_res = dict(state.get("grounding_result", {}))
        if removed_fabricated:
            existing_ungrounded = list(grounding_res.get("ungrounded_claims", []))
            for sk in removed_fabricated:
                existing_ungrounded.append(f"Removed unsupported JD skill not in resume: {sk}")
            grounding_res["ungrounded_claims"] = existing_ungrounded

        return {
            "tailored_draft": draft.model_dump(),
            "fabricated_skills_removed": removed_fabricated,
            "grounding_result": grounding_res,
            "ats_report": {
                "before_keyword_coverage_pct": before_report.keyword_coverage_pct,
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
            },
            "current_step": "ats_optimized",
        }

    # Stage 9: Resume Quality Evaluation Node (Deterministic)
    def quality_evaluation_node(state: ApplicationGraphState) -> dict[str, Any]:
        quality = evaluate_resume_quality(
            original_text=state.get("resume_text", ""),
            draft_dict=state.get("tailored_draft", {}),
            jd_analysis=state.get("jd_analysis", {}),
        )
        grounding_ok = state.get("grounding_result", {}).get("is_valid", True)
        repair_notes: list[str] = []
        if not grounding_ok:
            ungrounded = state.get("grounding_result", {}).get("ungrounded_claims", [])
            repair_notes.append(
                "Fix ungrounded claims by citing valid evidence IDs and removing "
                "unsupported metrics: " + "; ".join(ungrounded[:3])
            )
        if not quality["is_acceptable"]:
            repair_notes.append("Fix quality issues: " + "; ".join(quality["issues"]))

        return {
            "quality_report": quality,
            "repair_instructions": " | ".join(repair_notes),
            "current_step": "quality_evaluated",
        }

    def route_after_quality(state: ApplicationGraphState) -> str:
        retry_count = state.get("retry_count", 0)
        grounding_ok = state.get("grounding_result", {}).get("is_valid", True)
        quality_ok = state.get("quality_report", {}).get("is_acceptable", True)
        if (not grounding_ok or not quality_ok) and retry_count < 1:
            return "resume_optimization"
        return "final_resume_generation"

    # Stage 10: Final Resume Generation Node
    def final_resume_generation_node(state: ApplicationGraphState) -> dict[str, Any]:
        draft = TailoredResumeDraft.model_validate(state["tailored_draft"])
        jd_info = state.get("jd_analysis", {})
        parsed = state.get("parsed_resume", {})

        draft.target_company = str(jd_info.get("company_name") or "").strip()
        draft.target_role = str(jd_info.get("role_title") or "").strip()
        if not draft.candidate_header and parsed.get("candidate_header"):
            draft.candidate_header = str(parsed["candidate_header"])
        if not draft.education_certifications:
            draft.education_certifications = [
                *[str(e) for e in parsed.get("education", []) if str(e).strip()],
                *[str(c) for c in parsed.get("certifications", []) if str(c).strip()],
            ]

        missing_req = state.get("skill_match", {}).get("missing_required_skills", [])
        if missing_req and not draft.questions_for_user:
            draft.questions_for_user = [
                f"Do you have experience with {sk}? "
                "It is required in the JD but not in your resume."
                for sk in missing_req[:5]
            ]

        return {
            "tailored_draft": draft.model_dump(),
            "current_step": "final_resume_generated",
        }

    # HITL Approval Gate
    def human_approval_gate(state: ApplicationGraphState) -> dict[str, Any]:
        decision = interrupt(
            {
                "gate": "approve_tailored_resume",
                "grounding_valid": state.get("grounding_result", {}).get("is_valid", False),
                "ats_keyword_coverage_pct": state.get("ats_report", {}).get(
                    "keyword_coverage_pct", 0
                ),
            }
        )
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        return {"user_approved": approved, "current_step": "approved" if approved else "rejected"}

    builder = StateGraph(ApplicationGraphState)
    builder.add_node("resume_parsing", resume_parsing_node)
    builder.add_node("jd_analysis", jd_analysis_node)
    builder.add_node("rag_retrieval", rag_retrieval_node)
    builder.add_node("skill_matching", skill_matching_node)
    builder.add_node("fit_analysis", fit_analysis_node)
    builder.add_node("resume_optimization", resume_optimization_node)
    builder.add_node("claim_validation", claim_validation_node)
    builder.add_node("ats_readiness", ats_optimization_node)
    builder.add_node("quality_evaluation", quality_evaluation_node)
    builder.add_node("final_resume_generation", final_resume_generation_node)
    builder.add_node("human_approval", human_approval_gate)

    builder.add_edge(START, "resume_parsing")
    builder.add_edge("resume_parsing", "jd_analysis")
    builder.add_edge("jd_analysis", "rag_retrieval")
    builder.add_edge("rag_retrieval", "skill_matching")
    builder.add_edge("skill_matching", "fit_analysis")
    builder.add_edge("fit_analysis", "resume_optimization")
    builder.add_edge("resume_optimization", "claim_validation")
    builder.add_edge("claim_validation", "ats_readiness")
    builder.add_edge("ats_readiness", "quality_evaluation")
    builder.add_conditional_edges(
        "quality_evaluation",
        route_after_quality,
        {
            "resume_optimization": "resume_optimization",
            "final_resume_generation": "final_resume_generation",
        },
    )
    builder.add_edge("final_resume_generation", "human_approval")
    builder.add_edge("human_approval", END)

    return builder.compile(checkpointer=checkpointer or MemorySaver())
