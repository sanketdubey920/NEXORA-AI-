"""Tests for Deterministic Claim-Grounding, ATS Readiness, RAG Isolation, and LangGraph HITL."""

from uuid import uuid4

from langgraph.types import Command

from app.ai.graphs.application_graph import build_application_pack_graph
from app.ai.rag.pipeline import ChunkMetadata, retrieve_for_user, split_career_document
from app.ai.schemas import (
    ClaimEvidenceLink,
    FitAnalysisOutput,
    JDAnalysisOutput,
    RequirementMatch,
    TailoredResumeDraft,
)
from app.services.ats_readiness_engine import evaluate_ats_readiness
from app.services.claim_grounding_validator import validate_claim_grounding


def test_claim_grounding_blocks_fabricated_facts() -> None:
    draft = TailoredResumeDraft(
        summary="Backend engineer",
        skills=["Python", "FastAPI"],
        experience_bullets=[
            ClaimEvidenceLink(
                claim_text="Built FastAPI microservices",
                evidence_fact_ids=["fact-1"],
            ),
            ClaimEvidenceLink(
                claim_text="Led 50-person Kubernetes migration",
                evidence_fact_ids=["non-existent-fact-999"],
            ),
        ],
    )
    result = validate_claim_grounding(draft, verified_fact_ids={"fact-1"})
    assert result.is_valid is False
    assert "Led 50-person Kubernetes migration" in result.ungrounded_claims
    assert "non-existent-fact-999" in result.invalid_fact_ids


def test_ats_readiness_deterministic_checks() -> None:
    resume = (
        "Ada Lovelace | ada@example.com\n"
        "Experience\nBuilt Python and FastAPI APIs with PostgreSQL.\n"
        "Education\nB.S. Computer Science\n"
        "Skills\nPython, FastAPI, PostgreSQL"
    )
    report = evaluate_ats_readiness(resume, required_skills=["Python", "FastAPI", "Kubernetes"])
    assert report.keyword_coverage_pct == 67
    assert "Python" in report.matched_keywords
    assert "Kubernetes" in report.missing_keywords
    assert "not an employer ATS score" in report.disclaimer


def test_rag_chunking_and_tenant_isolation() -> None:
    user_a = uuid4()
    user_b = uuid4()
    docs_a = split_career_document(
        "Built LangGraph multi-agent system with PostgreSQL.",
        ChunkMetadata(user_id=str(user_a), source_type="resume", document_id="doc-a"),
    )
    docs_b = split_career_document(
        "Managed AWS Kubernetes clusters.",
        ChunkMetadata(user_id=str(user_b), source_type="resume", document_id="doc-b"),
    )

    class FakeVectorStore:
        def __init__(self, docs):
            self.docs = docs

        def similarity_search(self, query: str, k: int = 5, filter: dict | None = None):
            uid = (filter or {}).get("user_id")
            return [d for d in self.docs if d.metadata.get("user_id") == uid][:k]

    store = FakeVectorStore([*docs_a, *docs_b])
    res_a = retrieve_for_user(store, user_a, "LangGraph")
    assert len(res_a) == 1
    assert res_a[0].metadata["user_id"] == str(user_a)


def test_langgraph_application_pack_hitl_workflow() -> None:
    class FakeStructuredLLM:
        def __init__(self, output):
            self.output = output

        def with_structured_output(self, schema):
            output = self.output

            class _Runnable:
                def invoke(self, _input, config=None):
                    return output

            from langchain_core.runnables import RunnableLambda

            return RunnableLambda(lambda x: output)

    class RouterFakeLLM:
        def with_structured_output(self, schema):
            from langchain_core.runnables import RunnableLambda

            if schema is JDAnalysisOutput:
                return RunnableLambda(
                    lambda _x: JDAnalysisOutput(
                        company_name="Acme Corp",
                        role_title="Backend Engineer",
                        required_skills=["Python", "FastAPI"],
                    )
                )
            if schema is FitAnalysisOutput:
                return RunnableLambda(
                    lambda _x: FitAnalysisOutput(
                        matches=[
                            RequirementMatch(
                                requirement="Python",
                                status="evidenced",
                                evidence_fact_ids=["fact-1"],
                            )
                        ],
                        estimated_alignment_pct=90,
                    )
                )
            return RunnableLambda(
                lambda _x: TailoredResumeDraft(
                    summary="Ada Lovelace — ada@example.com — Backend Engineer",
                    skills=["Python", "FastAPI"],
                    experience_bullets=[
                        ClaimEvidenceLink(
                            claim_text="Built FastAPI services in Python",
                            evidence_fact_ids=["fact-1"],
                        )
                    ],
                )
            )

    fake_llm = RouterFakeLLM()
    graph = build_application_pack_graph(fast_llm=fake_llm, reasoning_llm=fake_llm)
    config = {"configurable": {"thread_id": "test-thread-1"}}

    paused = graph.invoke(
        {
            "user_id": "u-1",
            "application_id": "app-1",
            "jd_text": "Hiring Backend Engineer with Python and FastAPI.",
            "resume_text": "Ada Lovelace ada@example.com Experience Python FastAPI",
            "verified_facts": [{"id": "fact-1", "category": "skill", "value": "Python"}],
        },
        config=config,
    )
    assert paused["grounding_result"]["is_valid"] is True
    assert "__interrupt__" in paused

    resumed = graph.invoke(Command(resume={"approved": True}), config=config)
    assert resumed["user_approved"] is True
    assert resumed["current_step"] == "approved"


def test_resume_optimization_full_sections_and_ats_export() -> None:
    import io

    import docx
    import pymupdf

    from app.tools.document_exporter import (
        export_resume_to_docx,
        export_resume_to_pdf,
        extract_full_export_sections,
    )

    draft = TailoredResumeDraft(
        candidate_header="Jane Doe | jane@example.com | GitHub",
        summary="Backend Python Engineer focused on FastAPI and PostgreSQL services.",
        skills=["Python", "FastAPI", "PostgreSQL"],
        skill_categories={
            "Languages": ["Python"],
            "Frameworks & Databases": ["FastAPI", "PostgreSQL"],
        },
        experience_bullets=[
            ClaimEvidenceLink(
                claim_text="Built FastAPI microservices backed by PostgreSQL.",
                evidence_fact_ids=["f1"],
            )
        ],
        project_bullets=[
            ClaimEvidenceLink(
                claim_text="RAG Career Agent using LangGraph and pgvector.",
                evidence_fact_ids=["f2"],
                source_section="projects",
            )
        ],
        education_certifications=["B.S. in Computer Science", "AWS Certified Developer"],
        before_after_summary=["Rewrote summary for Backend Python role", "Categorized skills"],
    )
    sections = extract_full_export_sections(draft.model_dump())
    assert sections["skill_categories"]["Languages"] == ["Python"]
    assert "B.S. in Computer Science" in sections["education_certifications"]

    docx_bytes = export_resume_to_docx(
        "Jane Doe — Backend Engineer",
        sections["summary"],
        sections["skills"],
        sections["experience_bullets"],
        sections["project_bullets"],
        candidate_header=sections["candidate_header"],
        skill_categories=sections["skill_categories"],
        education_certifications=sections["education_certifications"],
    )
    doc = docx.Document(io.BytesIO(docx_bytes))
    docx_text = "\n".join(p.text for p in doc.paragraphs)
    assert "Languages: Python" in docx_text
    assert "AWS Certified Developer" in docx_text

    pdf_bytes = export_resume_to_pdf(
        "Jane Doe — Backend Engineer",
        sections["summary"],
        sections["skills"],
        sections["experience_bullets"],
        sections["project_bullets"],
        candidate_header=sections["candidate_header"],
        skill_categories=sections["skill_categories"],
        education_certifications=sections["education_certifications"],
    )
    pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    pdf_text = "\n".join(page.get_text() for page in pdf_doc)
    pdf_doc.close()
    assert "PROFESSIONAL SUMMARY" in pdf_text
    assert "TECHNICAL SKILLS" in pdf_text
    assert "EDUCATION & CERTIFICATIONS" in pdf_text
