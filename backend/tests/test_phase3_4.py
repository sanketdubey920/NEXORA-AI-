"""Integration tests for Application Pack HITL, Resume Export, Immutability, and Mock Interview."""

import io
from collections.abc import Generator

import docx
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.prompts.interview_and_docs import MockInterviewEvaluation
from app.ai.schemas import (
    ClaimEvidenceLink,
    FitAnalysisOutput,
    JDAnalysisOutput,
    RequirementMatch,
    TailoredResumeDraft,
)
from app.db.session import get_db
from app.main import app
from app.models import Base


def _sample_docx(text: str) -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture()
def client() -> Generator[TestClient]:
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

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_tailoring_approval_export_and_history_immutability(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "eng@example.com", "password": "Password123!", "full_name": "Grace Hopper"},
    )
    assert reg.status_code == 201
    client.headers["X-CSRF-Token"] = reg.json()["csrf_token"]

    # Add a verified profile fact
    fact_res = client.post(
        "/api/v1/profile/facts",
        json={
            "category": "experience",
            "structured_value": {"role": "Compiler Engineer", "tech": ["Python", "FastAPI"]},
            "evidence_reference": "Built compiler backend",
        },
    )
    fact_id = fact_res.json()["id"]

    # Upload master resume v1
    up_v1 = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "grace_v1.docx",
                _sample_docx("Grace Hopper grace@example.com Python FastAPI"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up_v1.status_code == 201
    v1 = up_v1.json()

    # Create application
    app_res = client.post(
        "/api/v1/applications",
        json={
            "company_name": "TechCo",
            "role_title": "Senior Backend Engineer",
            "jd_text": "Need Python and FastAPI.",
        },
    )
    app_id = app_res.json()["id"]

    # Mock LLM for ApplicationPackGraph
    class FakeLLM:
        def with_structured_output(self, schema):
            if schema is JDAnalysisOutput:
                return RunnableLambda(
                    lambda _x: JDAnalysisOutput(
                        company_name="TechCo",
                        role_title="Senior Backend Engineer",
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
                                evidence_fact_ids=[fact_id],
                            )
                        ],
                        estimated_alignment_pct=95,
                    )
                )
            return RunnableLambda(
                lambda _x: TailoredResumeDraft(
                    summary="Grace Hopper | grace@example.com | Senior Backend Engineer",
                    skills=["Python", "FastAPI"],
                    experience_bullets=[
                        ClaimEvidenceLink(
                            claim_text="Built FastAPI services in Python",
                            evidence_fact_ids=[fact_id],
                        )
                    ],
                )
            )

    monkeypatch.setattr(
        "app.services.application_workflow_service.get_chat_model",
        lambda tier="fast": FakeLLM(),
        raising=False,
    )
    monkeypatch.setattr(
        "app.ai.graphs.application_graph.get_chat_model",
        lambda tier="fast": FakeLLM(),
    )

    # 1. Run Analysis -> Pauses at HITL approval gate
    analyze_res = client.post(f"/api/v1/applications/{app_id}/analyze")
    assert analyze_res.status_code == 200
    assert analyze_res.json()["status"] == "waiting_approval"
    assert analyze_res.json()["grounding_result"]["is_valid"] is True

    # 2. Approve Resume -> Creates immutable job_specific v2
    approve_res = client.post(
        f"/api/v1/applications/{app_id}/approve-resume",
        json={"approved": True},
    )
    assert approve_res.status_code == 200
    v2 = approve_res.json()["approved_resume_version"]
    assert v2["version_number"] == 2
    assert v2["version_type"] == "job_specific"

    # 3. Export v2 as PDF and DOCX
    pdf_res = client.get(f"/api/v1/resumes/{v2['id']}/export?format=pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")

    docx_res = client.get(f"/api/v1/resumes/{v2['id']}/export?format=docx")
    assert docx_res.status_code == 200
    assert docx_res.content.startswith(b"PK\x03\x04")

    # 4. Regression: Updating master resume (v3) must NOT alter past application snapshots
    up_v3 = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "grace_v3.docx",
                _sample_docx("Updated Master Resume v3"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"document_id": v1["document_id"]},
    )
    assert up_v3.status_code == 201
    assert up_v3.json()["version_number"] == 3

    details = client.get(f"/api/v1/applications/{app_id}/details").json()
    assert details["application"]["selected_resume_version_id"] == v1["id"]
    assert details["application"]["approved_resume_version_id"] == v2["id"]


def test_cyclic_mock_interview_flow(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "mock@example.com", "password": "Password123!", "full_name": "Alan Turing"},
    )
    assert reg.status_code == 201
    client.headers["X-CSRF-Token"] = reg.json()["csrf_token"]

    up = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "alan.docx",
                _sample_docx("Alan Turing Python algorithms"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201

    app_id = client.post(
        "/api/v1/applications",
        json={"company_name": "Bletchley", "role_title": "Researcher", "jd_text": "Algorithms"},
    ).json()["id"]

    class FakeMockLLM:
        def with_structured_output(self, schema):
            return RunnableLambda(
                lambda _x: MockInterviewEvaluation(
                    technical_correctness=5,
                    relevance=5,
                    structure_clarity=4,
                    evidence_examples=4,
                    conciseness=5,
                    strengths=["Clear explanation"],
                    improvements=["Add complexity bounds"],
                )
            )

    monkeypatch.setattr(
        "app.ai.graphs.mock_interview_graph.get_chat_model",
        lambda tier="reasoning": FakeMockLLM(),
    )

    start_res = client.post(f"/api/v1/applications/{app_id}/mock-interviews")
    assert start_res.status_code == 200
    session_id = start_res.json()["session_id"]
    assert start_res.json()["question_index"] == 0

    ans_res = client.post(
        f"/api/v1/mock-interviews/{session_id}/answer",
        json={"answer": "I used a state machine to solve the problem cleanly."},
    )
    assert ans_res.status_code == 200
    assert ans_res.json()["evaluation"]["technical_correctness"] == 5
    assert ans_res.json()["next_question"] is not None
    assert ans_res.json()["completed"] is False
