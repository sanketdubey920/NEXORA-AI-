"""Comprehensive integration tests for the 10-stage Resume Tailoring workflow (14 scenarios)."""

import io
from collections.abc import Generator
from uuid import uuid4

import docx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.graphs.application_graph import build_application_pack_graph
from app.ai.graphs.orchestrator_graph import classify_intent_deterministic
from app.ai.schemas import (
    ClaimEvidenceLink,
    FitAnalysisOutput,
    JDAnalysisOutput,
    ParsedResumeExperience,
    ParsedResumeOutput,
    ParsedResumeProject,
    RequirementMatch,
    TailoredResumeDraft,
)
from app.db.session import get_db
from app.main import app, rate_limiter
from app.models import Base
from app.models.application import Analysis, GeneratedArtifact, JobApplication
from app.models.career import ResumeVersion
from app.services.application_workflow_service import (
    approve_tailored_resume_workflow,
    run_application_analysis_workflow,
)
from app.services.storage_service import ObjectStorageService


def _make_sample_resume_docx() -> bytes:
    doc = docx.Document()
    doc.add_paragraph("Jane Doe | jane@example.com | github.com/janedoe")
    doc.add_paragraph(
        "Software Engineer with 3 years of experience building Python web APIs and data tools."
    )
    doc.add_paragraph("Skills: Python, FastAPI, PostgreSQL, Docker, React, Git")
    doc.add_paragraph("Experience:")
    doc.add_paragraph(
        "- Built RESTful microservices with FastAPI and PostgreSQL serving 50k users."
    )
    doc.add_paragraph("- Containerized backend services using Docker for CI/CD deployments.")
    doc.add_paragraph("Projects:")
    doc.add_paragraph("- Portfolio Website: Built a personal blog using React and Markdown.")
    doc.add_paragraph(
        "- AI Career RAG Agent: Implemented LangGraph workflow and pgvector search in Python."
    )
    doc.add_paragraph("Education: B.S. in Computer Science, State University")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class _DeterministicTailoringLLM:
    """Simulates realistic structured LLM responses across all graph schemas."""

    def __init__(
        self,
        *,
        jd_output: JDAnalysisOutput,
        inject_fabricated_skill: str | None = None,
        fail_first_tailor: bool = False,
        fail_always_tailor: bool = False,
    ) -> None:
        self.jd_output = jd_output
        self.inject_fabricated_skill = inject_fabricated_skill
        self.fail_first_tailor = fail_first_tailor
        self.fail_always_tailor = fail_always_tailor
        self._tailor_calls = 0

    def with_structured_output(self, schema):
        if schema is ParsedResumeOutput:
            return RunnableLambda(
                lambda _x: ParsedResumeOutput(
                    candidate_header="Jane Doe | jane@example.com | github.com/janedoe",
                    summary=(
                        "Software Engineer with 3 years of experience building Python web APIs "
                        "and data tools."
                    ),
                    technical_skills=["Python", "FastAPI", "PostgreSQL", "Docker", "React", "Git"],
                    experience=[
                        ParsedResumeExperience(
                            role="Software Engineer",
                            company="TechCo",
                            duration="2022-2025",
                            bullets=[
                                "Built RESTful microservices with FastAPI and PostgreSQL "
                                "serving 50k users.",
                                "Containerized backend services using Docker for CI/CD "
                                "deployments.",
                            ],
                        )
                    ],
                    projects=[
                        ParsedResumeProject(
                            name="Portfolio Website",
                            description="Built a personal blog using React and Markdown.",
                            technologies=["React"],
                        ),
                        ParsedResumeProject(
                            name="AI Career RAG Agent",
                            description=(
                                "Implemented LangGraph workflow and pgvector search in Python."
                            ),
                            technologies=["Python", "LangGraph", "pgvector"],
                        ),
                    ],
                    education=["B.S. in Computer Science, State University"],
                )
            )
        if schema is JDAnalysisOutput:
            return RunnableLambda(lambda _x: self.jd_output)
        if schema is FitAnalysisOutput:
            return RunnableLambda(
                lambda _x: FitAnalysisOutput(
                    matches=[
                        RequirementMatch(
                            requirement=sk,
                            status="evidenced",
                            evidence_fact_ids=["resume-raw"],
                        )
                        for sk in self.jd_output.required_skills[:2]
                    ],
                    gaps=[f"Missing: {sk}" for sk in self.jd_output.required_skills[2:]],
                    estimated_alignment_pct=75,
                )
            )

        def _tailor(inp):
            self._tailor_calls += 1
            if self.fail_always_tailor:
                raise ValueError("Simulated invalid LLM JSON output")
            if self.fail_first_tailor and self._tailor_calls == 1:
                raise ValueError("Transient invalid structured output")

            # Use actual fact ID from facts_json if available
            import json

            facts = json.loads(inp["facts_json"]) if isinstance(inp, dict) else []
            fact_id = str(facts[0]["id"]) if facts else "resume-raw"

            skills = ["Python", "FastAPI", "PostgreSQL", "Docker", "React", "Git"]
            if self.inject_fabricated_skill:
                skills.append(self.inject_fabricated_skill)

            role = self.jd_output.role_title
            company = self.jd_output.company_name
            return TailoredResumeDraft(
                candidate_header="Jane Doe | jane@example.com | github.com/janedoe",
                summary=(
                    f"Backend & AI Engineer targeting the {role} role at {company}, "
                    "specializing in Python, FastAPI, PostgreSQL, and Docker microservices."
                ),
                skills=skills,
                skill_categories={
                    "Backend & Languages": ["Python", "FastAPI", "PostgreSQL"],
                    "DevOps & Frontend": ["Docker", "React", "Git"],
                },
                experience_bullets=[
                    ClaimEvidenceLink(
                        claim_text=(
                            "Engineered scalable Python & FastAPI microservices backed by "
                            "PostgreSQL serving 50k users."
                        ),
                        evidence_fact_ids=[fact_id],
                        source_section="experience",
                    ),
                    ClaimEvidenceLink(
                        claim_text=(
                            "Containerized production backend services with Docker to streamline "
                            "CI/CD deployments."
                        ),
                        evidence_fact_ids=[fact_id],
                        source_section="experience",
                    ),
                ],
                project_bullets=[
                    # Reordered: AI Career RAG Agent moved first for backend/AI relevance
                    ClaimEvidenceLink(
                        claim_text=(
                            "AI Career RAG Agent: Architected a Python LangGraph multi-step "
                            "workflow with pgvector semantic retrieval."
                        ),
                        evidence_fact_ids=[fact_id],
                        source_section="projects",
                    ),
                    ClaimEvidenceLink(
                        claim_text="Portfolio Website: Developed a personal blog with React.",
                        evidence_fact_ids=[fact_id],
                        source_section="projects",
                    ),
                ],
                education_certifications=["B.S. in Computer Science, State University"],
                before_after_summary=[
                    f"Rewrote Professional Summary for {role} at {company}.",
                    "Reordered AI Career RAG Agent above Portfolio Website for JD relevance.",
                ],
                change_log=["Targeted summary", "Prioritized Python/FastAPI/PostgreSQL skills"],
            )

        return RunnableLambda(_tailor)


@pytest.fixture()
def test_client_and_db(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db() -> Generator[Session]:
        db = factory()
        try:
            yield db
        finally:
            db.close()

    memory_saver = MemorySaver()
    monkeypatch.setattr(
        "app.services.application_workflow_service._get_checkpointer",
        lambda: memory_saver,
    )
    monkeypatch.setattr(rate_limiter, "check_allowed", lambda *_args, **_kwargs: (True, 1))
    monkeypatch.setattr(ObjectStorageService, "uses_s3", property(lambda _self: False))
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()


def _register_and_upload_resume(client: TestClient) -> str:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"tailor-{uuid4()}@example.com",
            "password": "Password123!",
            "full_name": "Jane Doe",
        },
    )
    assert reg.status_code == 201
    client.headers["X-CSRF-Token"] = reg.json()["csrf_token"]

    up = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "master_resume.docx",
                _make_sample_resume_docx(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201
    return up.json()["id"]


def test_intent_routing_for_jd_and_followup_refinements() -> None:
    assert (
        classify_intent_deterministic("Make my resume more suitable for this role.")
        == "resume_tailoring"
    )
    assert classify_intent_deterministic("Improve my project descriptions") == "resume_tailoring"
    assert classify_intent_deterministic("Make it more ATS-friendly") == "resume_tailoring"
    assert (
        classify_intent_deterministic(
            "About the role: We are looking for a Senior Backend Engineer with Python, FastAPI, "
            "and Kubernetes. Responsibilities include designing APIs and scaling databases."
        )
        == "resume_tailoring"
    )


def test_tailoring_relevant_jd_reorders_projects_blocks_fabrication_and_exports_docs(
    test_client_and_db: tuple[TestClient, sessionmaker],
) -> None:
    """Covers scenarios 1, 3, 5, 6, 7, 8, 9, 11, 12."""
    client, factory = test_client_and_db
    master_id = _register_and_upload_resume(client)

    app_resp = client.post(
        "/api/v1/applications",
        json={
            "company_name": "Stripe",
            "role_title": "Backend Python Engineer",
            "jd_text": (
                "Hiring Backend Python Engineer with Python, FastAPI, PostgreSQL, Docker, "
                "and Kubernetes experience."
            ),
            "selected_resume_version_id": master_id,
        },
    )
    assert app_resp.status_code == 201
    app_id = app_resp.json()["id"]

    llm = _DeterministicTailoringLLM(
        jd_output=JDAnalysisOutput(
            company_name="Stripe",
            role_title="Backend Python Engineer",
            required_skills=["Python", "FastAPI", "PostgreSQL", "Kubernetes"],
            preferred_skills=["Docker"],
            ats_keywords=["microservices"],
        ),
        inject_fabricated_skill="Kubernetes",  # Not in Jane's resume -> must be stripped!
    )

    with factory() as db:
        master_before = db.scalar(
            select(ResumeVersion).where(ResumeVersion.id == uuid4().__class__(master_id))
        )
        user_id = master_before.user_id
        orig_hash = master_before.content_hash
        orig_text = master_before.extracted_content["raw_text"]

        result = run_application_analysis_workflow(
            db, user_id, uuid4().__class__(app_id), fast_llm=llm, reasoning_llm=llm
        )

        # Scenario 7: Tailored resume contains actual modifications
        draft = result["tailored_draft"]
        assert "Stripe" in draft["summary"]
        assert draft["summary"] != orig_text

        # Scenario 6: Multiple projects reordered by JD relevance (AI Career RAG Agent first)
        assert draft["project_bullets"][0]["claim_text"].startswith("AI Career RAG Agent")

        # Scenario 5 & 8: Fabricated JD skill (Kubernetes) stripped & reported as missing/ungrounded
        assert "Kubernetes" not in draft["skills"]
        assert "Kubernetes" in result["ats_report"]["missing_keywords"]
        assert any("Kubernetes" in c for c in result["grounding_result"]["ungrounded_claims"])

        # Approve & save job-specific version
        tailored_ver = approve_tailored_resume_workflow(
            db, user_id, uuid4().__class__(app_id), approved=True
        )
        assert tailored_ver is not None
        assert tailored_ver.version_type == "job_specific"
        tailored_id = str(tailored_ver.id)

        # Scenario 9: Original master resume remains unchanged
        db.refresh(master_before)
        assert master_before.content_hash == orig_hash
        assert master_before.extracted_content["raw_text"] == orig_text

    # Scenario 11: Generated DOCX contains modified content
    docx_resp = client.get(f"/api/v1/resumes/{tailored_id}/export?format=docx")
    assert docx_resp.status_code == 200
    exported_doc = docx.Document(io.BytesIO(docx_resp.content))
    docx_text = "\n".join(p.text for p in exported_doc.paragraphs)
    assert "Backend & AI Engineer targeting the Backend Python Engineer role at Stripe" in docx_text
    assert "AI Career RAG Agent" in docx_text
    assert "Kubernetes" not in docx_text

    # Scenario 12: Generated PDF contains modified content
    pdf_resp = client.get(f"/api/v1/resumes/{tailored_id}/export?format=pdf")
    assert pdf_resp.status_code == 200
    pdf_doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    pdf_text = "\n".join(page.get_text() for page in pdf_doc)
    pdf_doc.close()
    assert "PROFESSIONAL SUMMARY" in pdf_text
    assert "Stripe" in pdf_text
    assert "AI Career RAG Agent" in pdf_text
    assert "Kubernetes" not in pdf_text


def test_unrelated_jd_and_missing_skills_reported_as_gaps(
    test_client_and_db: tuple[TestClient, sessionmaker],
) -> None:
    """Covers scenarios 2 & 4: Unrelated JD / resume lacks several required skills."""
    client, factory = test_client_and_db
    master_id = _register_and_upload_resume(client)

    app_resp = client.post(
        "/api/v1/applications",
        json={
            "company_name": "MedTech",
            "role_title": "Embedded Firmware Engineer",
            "jd_text": "Seeking Embedded Firmware Engineer with C, Rust, RTOS, ARM Cortex-M, JTAG.",
            "selected_resume_version_id": master_id,
        },
    )
    assert app_resp.status_code == 201
    app_id = app_resp.json()["id"]

    llm = _DeterministicTailoringLLM(
        jd_output=JDAnalysisOutput(
            company_name="MedTech",
            role_title="Embedded Firmware Engineer",
            required_skills=["C", "Rust", "RTOS", "ARM Cortex-M", "JTAG"],
        )
    )
    with factory() as db:
        master = db.scalar(
            select(ResumeVersion).where(ResumeVersion.id == uuid4().__class__(master_id))
        )
        result = run_application_analysis_workflow(
            db, master.user_id, uuid4().__class__(app_id), fast_llm=llm, reasoning_llm=llm
        )
        assert result["skill_match"]["original_match_score_pct"] == 0
        assert len(result["skill_match"]["missing_required_skills"]) == 5
        assert result["ats_report"]["keyword_coverage_pct"] == 0
        assert len(result["tailored_draft"]["questions_for_user"]) > 0


def test_separate_applications_produce_separate_tailored_resumes(
    test_client_and_db: tuple[TestClient, sessionmaker],
) -> None:
    """Covers scenario 10: Separate applications produce separate tailored resumes."""
    client, factory = test_client_and_db
    master_id = _register_and_upload_resume(client)

    app1 = client.post(
        "/api/v1/applications",
        json={
            "company_name": "Stripe",
            "role_title": "Backend Engineer",
            "jd_text": "Looking for Python and FastAPI backend engineer.",
            "selected_resume_version_id": master_id,
        },
    ).json()["id"]
    app2 = client.post(
        "/api/v1/applications",
        json={
            "company_name": "Datadog",
            "role_title": "Platform Engineer",
            "jd_text": "Looking for Python and Docker platform engineer.",
            "selected_resume_version_id": master_id,
        },
    ).json()["id"]

    with factory() as db:
        master = db.scalar(
            select(ResumeVersion).where(ResumeVersion.id == uuid4().__class__(master_id))
        )
        llm1 = _DeterministicTailoringLLM(
            jd_output=JDAnalysisOutput(
                company_name="Stripe",
                role_title="Backend Engineer",
                required_skills=["Python", "FastAPI"],
            )
        )
        llm2 = _DeterministicTailoringLLM(
            jd_output=JDAnalysisOutput(
                company_name="Datadog",
                role_title="Platform Engineer",
                required_skills=["Python", "Docker"],
            )
        )
        run_application_analysis_workflow(
            db, master.user_id, uuid4().__class__(app1), fast_llm=llm1, reasoning_llm=llm1
        )
        ver1 = approve_tailored_resume_workflow(
            db, master.user_id, uuid4().__class__(app1), approved=True
        )
        run_application_analysis_workflow(
            db, master.user_id, uuid4().__class__(app2), fast_llm=llm2, reasoning_llm=llm2
        )
        ver2 = approve_tailored_resume_workflow(
            db, master.user_id, uuid4().__class__(app2), approved=True
        )

        assert ver1 is not None and ver2 is not None
        assert ver1.id != ver2.id
        assert ver1.company_name == "Stripe"
        assert ver2.company_name == "Datadog"
        assert "Stripe" in ver1.extracted_content["summary"]
        assert "Datadog" in ver2.extracted_content["summary"]


def test_invalid_llm_output_retry_and_failure_does_not_corrupt_data(
    test_client_and_db: tuple[TestClient, sessionmaker],
) -> None:
    """Covers scenarios 13 & 14: Invalid LLM output handled safely; failure doesn't corrupt DB."""
    client, factory = test_client_and_db
    master_id = _register_and_upload_resume(client)

    app_id = client.post(
        "/api/v1/applications",
        json={
            "company_name": "Acme",
            "role_title": "Python Engineer",
            "jd_text": "Looking for Python and FastAPI.",
            "selected_resume_version_id": master_id,
        },
    ).json()["id"]

    # Scenario 13: Transient invalid output recovers via bounded retry
    llm_recover = _DeterministicTailoringLLM(
        jd_output=JDAnalysisOutput(
            company_name="Acme", role_title="Python Engineer", required_skills=["Python"]
        ),
        fail_first_tailor=True,
    )
    graph = build_application_pack_graph(fast_llm=llm_recover, reasoning_llm=llm_recover)
    paused = graph.invoke(
        {
            "user_id": "u1",
            "application_id": app_id,
            "jd_text": "Looking for Python and FastAPI.",
            "resume_text": "Jane Doe Python FastAPI PostgreSQL",
        },
        config={"configurable": {"thread_id": "retry-test-1"}},
    )
    assert "Acme" in paused["tailored_draft"]["summary"]

    # Scenario 14: Hard failure during generation does not corrupt existing application data
    llm_fail = _DeterministicTailoringLLM(
        jd_output=JDAnalysisOutput(
            company_name="Acme", role_title="Python Engineer", required_skills=["Python"]
        ),
        fail_always_tailor=True,
    )
    with factory() as db:
        master = db.scalar(
            select(ResumeVersion).where(ResumeVersion.id == uuid4().__class__(master_id))
        )
        with pytest.raises(ValueError, match="Simulated invalid LLM JSON output"):
            run_application_analysis_workflow(
                db,
                master.user_id,
                uuid4().__class__(app_id),
                fast_llm=llm_fail,
                reasoning_llm=llm_fail,
            )
        app_row = db.scalar(
            select(JobApplication).where(JobApplication.id == uuid4().__class__(app_id))
        )
        assert app_row is not None
        assert app_row.status == "preparing"
        assert app_row.approved_resume_version_id is None
        assert db.scalar(select(Analysis).where(Analysis.application_id == app_row.id)) is None
        assert (
            db.scalar(
                select(GeneratedArtifact).where(GeneratedArtifact.application_id == app_row.id)
            )
            is None
        )
