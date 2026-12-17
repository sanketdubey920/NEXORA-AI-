"""Tests for SSRF protection, Company Research, Career Progress, LinkedIn/GitHub, and Routing."""

import io
from collections.abc import Generator

import docx
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.graphs.orchestrator_graph import build_orchestrator_graph
from app.ai.prompts.advanced_agents import (
    CompanyResearchReport,
    LearningMilestone,
    LearningRoadmapOutput,
    ProfileImprovementOutput,
    SourceCitation,
)
from app.ai.schemas import ClaimEvidenceLink, TailoredResumeDraft
from app.db.session import get_db
from app.main import app
from app.models import Base
from app.services.claim_grounding_validator import validate_claim_grounding
from app.tools.safe_web import SSRFBlockedError, validate_public_https_url


def _sample_docx(text: str) -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture()
def isolated_clients() -> Generator[tuple[TestClient, TestClient]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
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
    with TestClient(app) as client_a, TestClient(app) as client_b:
        yield client_a, client_b
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://example.com",
        "file:///etc/passwd",
        "https://localhost/admin",
        "https://127.0.0.1:8000/health",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/internal",
        "https://[::1]/secret",
        "https://myservice.local/api",
    ],
)
def test_ssrf_blocks_internal_and_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(SSRFBlockedError):
        validate_public_https_url(bad_url)


def test_semantic_claim_grounding_catches_fabricated_metrics() -> None:
    draft = TailoredResumeDraft(
        summary="Backend Engineer",
        skills=["Python"],
        experience_bullets=[
            ClaimEvidenceLink(
                claim_text="Reduced API latency by 90% using Python.",
                evidence_fact_ids=["fact-1"],
            )
        ],
    )
    res = validate_claim_grounding(
        draft,
        verified_fact_ids={"fact-1"},
        evidence_text_map={"fact-1": "Built Python FastAPI backend services."},
    )
    assert res.is_valid is False
    assert res.claim_to_source_map[0]["reason"] == "unsupported_metric_in_claim"


@pytest.mark.parametrize(
    ("prompt", "expected_intent"),
    [
        ("Research this company and its engineering stack.", "company_research"),
        ("Show my career progress and trends.", "career_progress"),
        ("Create a skill roadmap for my gaps.", "skill_roadmap"),
        ("Improve my LinkedIn headline and About section.", "linkedin_improvement"),
        ("Give me GitHub README and repository tips.", "github_improvement"),
    ],
)
def test_orchestrator_routes_advanced_intents(prompt: str, expected_intent: str) -> None:
    graph = build_orchestrator_graph(skip_llm_synthesis=True)
    out = graph.invoke({"user_id": "u-1", "user_message": prompt})
    assert out["intent"] == expected_intent


def test_company_research_career_progress_and_profile_improvements(
    isolated_clients: tuple[TestClient, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_a, client_b = isolated_clients

    reg_a = client_a.post(
        "/api/v1/auth/register",
        json={"email": "adv-a@test.local", "password": "Password123!", "full_name": "Alice"},
    )
    assert reg_a.status_code == 201
    client_a.headers["X-CSRF-Token"] = reg_a.json()["csrf_token"]

    reg_b = client_b.post(
        "/api/v1/auth/register",
        json={"email": "adv-b@test.local", "password": "Password123!", "full_name": "Bob"},
    )
    assert reg_b.status_code == 201
    client_b.headers["X-CSRF-Token"] = reg_b.json()["csrf_token"]

    # Add verified skill & project
    fact_res = client_a.post(
        "/api/v1/profile/facts",
        json={
            "category": "skill",
            "structured_value": {"name": "Python"},
            "evidence_reference": "5 years Python",
        },
    )
    fact_id = fact_res.json()["id"]

    # Upload resume & create application
    client_a.post(
        "/api/v1/resumes",
        files={
            "file": (
                "alice.docx",
                _sample_docx("Alice Python FastAPI Docker"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    app_id = client_a.post(
        "/api/v1/applications",
        json={
            "company_name": "Stripe",
            "role_title": "Backend Engineer",
            "jd_text": "Python, Distributed Systems, Kubernetes",
        },
    ).json()["id"]

    # 1. Company Research SSRF guard + cited snapshot
    ssrf_res = client_a.post(
        f"/api/v1/applications/{app_id}/research",
        json={"company_url": "https://169.254.169.254/latest/meta-data/"},
    )
    assert ssrf_res.status_code == 400

    class FakeAdvLLM:
        def with_structured_output(self, schema):
            if schema is CompanyResearchReport:
                return RunnableLambda(
                    lambda _x: CompanyResearchReport(
                        company_overview="Stripe builds financial infrastructure.",
                        products_and_services=["Payments", "Billing"],
                        verified_sources=[
                            SourceCitation(
                                title="Stripe Docs",
                                url="https://stripe.com/docs",
                                retrieved_at="2026-12-09T00:00:00Z",
                            )
                        ],
                        unavailable_information=["Internal team size"],
                    )
                )
            if schema is LearningRoadmapOutput:
                return RunnableLambda(
                    lambda _x: LearningRoadmapOutput(
                        summary="Focus on Kubernetes and Distributed Systems.",
                        milestones=[
                            LearningMilestone(
                                target_skill="Kubernetes",
                                recommended_project="Deploy FastAPI on k3s",
                                steps=["Write Deployment YAML"],
                            )
                        ],
                    )
                )
            return RunnableLambda(
                lambda _x: ProfileImprovementOutput(
                    linkedin_headline="Backend Engineer | Python & FastAPI",
                    linkedin_about="Building reliable Python backend systems.",
                    github_bio_suggestion="Python & FastAPI developer.",
                    github_portfolio_assessment="Strong backend foundations.",
                    evidence_fact_ids_used=[fact_id],
                )
            )

    monkeypatch.setattr(
        "app.api.routes.research_and_career.get_chat_model",
        lambda tier="reasoning": FakeAdvLLM(),
    )
    monkeypatch.setattr(
        "app.services.career_progress_service.get_chat_model",
        lambda tier="reasoning": FakeAdvLLM(),
    )

    research_res = client_a.post(f"/api/v1/applications/{app_id}/research")
    assert research_res.status_code == 200
    assert research_res.json()["verified_sources"][0]["url"] == "https://stripe.com/docs"
    assert "Internal team size" in research_res.json()["unavailable_information"]
    assert client_b.post(f"/api/v1/applications/{app_id}/research").status_code == 404

    # 2. Career Progress & Learning Roadmap + Progress Update + IDOR
    prog_res = client_a.get("/api/v1/career/progress")
    assert prog_res.status_code == 200
    assert "Python" in prog_res.json()["metrics"]["verified_skills"]

    plan_res = client_a.post("/api/v1/career/learning-plans")
    assert plan_res.status_code == 201
    item_id = plan_res.json()["items"][0]["id"]

    # Bob cannot mutate Alice's learning item
    assert (
        client_b.patch(
            f"/api/v1/career/learning-items/{item_id}", json={"is_completed": True}
        ).status_code
        == 404
    )
    toggle_res = client_a.patch(
        f"/api/v1/career/learning-items/{item_id}", json={"is_completed": True}
    )
    assert toggle_res.status_code == 200
    assert toggle_res.json()["plan_progress_pct"] == 100.0

    # 3. LinkedIn & GitHub Improvement Agent
    imp_res = client_a.post(
        "/api/v1/career/profile-improvements",
        json={"target_role": "Backend Engineer", "pasted_profile_text": "Python dev"},
    )
    assert imp_res.status_code == 200
    assert fact_id in imp_res.json()["evidence_fact_ids_used"]
