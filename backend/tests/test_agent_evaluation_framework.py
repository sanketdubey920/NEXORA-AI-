"""Comprehensive AI Agent Evaluation Framework & Benchmark Dataset."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.graphs.orchestrator_graph import (
    assess_context_completeness,
    build_orchestrator_graph,
    classify_intent_deterministic,
    select_model_tier_for_intent,
)
from app.ai.rag.loaders import load_resume_version_documents
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app, rate_limiter
from app.models import Base
from app.models.application import JobApplication, JobDescription
from app.models.career import CareerProfile, ProfileFact, ResumeDocument, ResumeVersion
from app.models.user import User
from app.services.rag_indexing_service import retrieve_application_evidence
from app.services.storage_service import ObjectStorageService

# 12-category realistic evaluation dataset
INTENT_EVAL_DATASET: list[tuple[str, str]] = [
    # 1. General career questions
    ("How should I structure a backend engineering portfolio?", "general_career_qa"),
    # 2. Resume analysis
    ("Analyze my resume and check its formatting readiness.", "resume_analysis"),
    # 3. JD analysis / tailoring
    (
        "About the role: We are looking for a Senior Python Engineer. "
        "Responsibilities include FastAPI services, PostgreSQL tuning, and Docker.",
        "resume_tailoring",
    ),
    # 4. Resume tailoring follow-up
    ("Make my resume more suitable for this role.", "resume_tailoring"),
    ("Improve my project descriptions", "resume_tailoring"),
    ("Make it more ATS-friendly", "resume_tailoring"),
    # 5. Skill gap
    ("What skills am I missing for a Staff Backend role?", "skill_gap"),
    # 6. Project finder
    ("Find relevant projects from my profile for an AI Engineer job.", "project_finder"),
    # 7. Interview prep
    ("Prepare me for a technical interview on distributed systems.", "interview_prep"),
    # 8. Company research
    ("Research Anthropic engineering tech stack on the web.", "company_research"),
    # 9. Career progress
    ("Show my career progress and verified skills trend.", "career_progress"),
    # 10. Skill roadmap
    ("Create a learning plan roadmap for Kubernetes.", "skill_roadmap"),
    # 11. LinkedIn improvement
    ("Improve my LinkedIn headline and about section.", "linkedin_improvement"),
    # 12. GitHub improvement
    ("Review my GitHub README and repository portfolio.", "github_improvement"),
]


def test_eval_intent_and_model_tier_routing_accuracy() -> None:
    """Measure intent detection accuracy and complexity-based model tiering."""
    correct = 0
    for prompt, expected in INTENT_EVAL_DATASET:
        predicted = classify_intent_deterministic(prompt)
        if predicted == expected:
            correct += 1
    accuracy = correct / len(INTENT_EVAL_DATASET)
    assert accuracy == 1.0, f"Intent accuracy dropped to {accuracy:.2%}"

    assert select_model_tier_for_intent("resume_tailoring") == "reasoning"
    assert select_model_tier_for_intent("skill_gap") == "reasoning"
    assert select_model_tier_for_intent("general_career_qa") == "fast"
    assert select_model_tier_for_intent("company_research") == "fast"


def test_eval_clarification_gate_on_missing_career_evidence() -> None:
    """Verify agent asks for missing resume instead of hallucinating on empty profile."""
    needs_clarif, msg = assess_context_completeness(
        "resume_analysis",
        {"has_active_resume": False, "verified_skills": []},
        [],
    )
    assert needs_clarif is True
    assert "upload" in msg.lower()

    needs_clarif_ok, _ = assess_context_completeness(
        "resume_analysis",
        {"has_active_resume": True, "verified_skills": ["Python"]},
        [{"source_type": "resume", "content": "Python FastAPI"}],
    )
    assert needs_clarif_ok is False


def test_eval_section_aware_rag_deduplication_and_user_isolation() -> None:
    """Verify section-aware chunking, app-scoped JD retrieval, deduplication, and isolation."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    user_a = User(email="eval-a@test.local", password_hash="x", full_name="Alice")  # noqa: S106
    user_b = User(email="eval-b@test.local", password_hash="x", full_name="Bob")  # noqa: S106
    db.add_all([user_a, user_b])
    db.flush()

    prof_a = CareerProfile(user_id=user_a.id, display_name="Alice", summary="Python Backend")
    db.add(prof_a)
    db.flush()

    doc_a = ResumeDocument(user_id=user_a.id, label="Alice Master")
    doc_b = ResumeDocument(user_id=user_b.id, label="Bob Master")
    db.add_all([doc_a, doc_b])
    db.flush()

    ver_a = ResumeVersion(
        document_id=doc_a.id,
        user_id=user_a.id,
        version_number=1,
        version_type="original",
        extracted_content={
            "raw_text": (
                "PROFESSIONAL SUMMARY\nBackend engineer specializing in Python and FastAPI.\n\n"
                "TECHNICAL SKILLS\nPython, FastAPI, PostgreSQL\n\n"
                "PROJECTS\nRAG Agent: Built LangGraph workflow with pgvector."
            )
        },
        content_hash="a" * 64,
    )
    ver_b = ResumeVersion(
        document_id=doc_b.id,
        user_id=user_b.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "SECRET BOB DATA: Embedded C++ Firmware Engineer."},
        content_hash="b" * 64,
    )
    db.add_all([ver_a, ver_b])
    db.flush()

    fact_a = ProfileFact(
        profile_id=prof_a.id,
        user_id=user_a.id,
        category="skill",
        structured_value={"name": "FastAPI"},
        source_type="resume_extracted",
        verification_status="verified",
    )
    db.add(fact_a)

    app_a = JobApplication(
        user_id=user_a.id,
        company_name="Stripe",
        role_title="Backend Engineer",
        selected_resume_version_id=ver_a.id,
    )
    db.add(app_a)
    db.flush()
    jd_a = JobDescription(
        application_id=app_a.id,
        user_id=user_a.id,
        original_text="Stripe Backend Engineer requiring Python, FastAPI, and PostgreSQL.",
    )
    db.add(jd_a)
    db.commit()

    # 1. Section-aware loader splits into distinct sections
    sec_docs = load_resume_version_documents(ver_a)
    sec_types = {d.metadata.get("section_type") for d in sec_docs}
    assert "technical_skills" in sec_types
    assert "projects" in sec_types

    # 2. Retrieval returns Alice's relevant sections + JD, never Bob's data, no duplicates
    chunks = retrieve_application_evidence(
        db=db,
        user_id=user_a.id,
        query="Python FastAPI RAG LangGraph",
        selected_resume_version_id=ver_a.id,
        application_id=app_a.id,
        k_per_source=4,
    )
    assert len(chunks) >= 2
    combined = "\n".join(c.content for c in chunks)
    assert "FastAPI" in combined
    assert "SECRET BOB DATA" not in combined
    assert len(chunks) == len({c.content for c in chunks})


def test_eval_multiturn_context_preservation_and_orchestrator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify multi-turn conversation history and orchestrator graph state."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(rate_limiter, "check_allowed", lambda *_a, **_k: (True, 1))
    monkeypatch.setattr(ObjectStorageService, "uses_s3", property(lambda _s: False))
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"eval-{uuid4()}@test.local",
                    "password": "Password123!",
                    "full_name": "Eval User",
                },
            )
            assert reg.status_code == 201
            client.headers["X-CSRF-Token"] = reg.json()["csrf_token"]

            conv_id = client.post("/api/v1/conversations", json={"title": "Eval"}).json()["id"]
            # Turn 1: Ask without resume -> clarification gate triggers cleanly even offline
            r1 = client.post(
                f"/api/v1/conversations/{conv_id}/messages",
                json={"content": "Analyze my resume strengths."},
            )
            assert r1.status_code == 200
            msgs = client.get(f"/api/v1/conversations/{conv_id}/messages").json()
            assert len(msgs) == 2
            assert msgs[0]["role"] == "user"
            assert msgs[1]["role"] == "assistant"
    finally:
        app.dependency_overrides.clear()

    # Verify orchestrator graph propagates career_context & conversation_history
    graph = build_orchestrator_graph(skip_llm_synthesis=True)
    res = graph.invoke(
        {
            "user_id": str(uuid4()),
            "user_message": "What skills am I missing for Backend Engineer?",
            "conversation_history": [{"role": "user", "content": "Targeting Stripe"}],
            "career_context": {"has_active_resume": True, "verified_skills": ["Python"]},
        }
    )
    assert res["intent"] == "skill_gap"
    assert res["panel_payload"]["intent"] == "skill_gap"


_HAS_LIVE_GEMINI = bool(get_settings().gemini_api_key) and os.environ.get("RUN_LIVE_AI_EVAL") == "1"


@pytest.mark.skipif(
    not _HAS_LIVE_GEMINI,
    reason="Set RUN_LIVE_AI_EVAL=1 with GEMINI_API_KEY to run live Gemini evaluation.",
)
def test_live_gemini_orchestrator_end_to_end() -> None:
    """Live Gemini evaluation verifying real LLM response quality and grounding."""
    graph = build_orchestrator_graph(skip_llm_synthesis=False)
    res = graph.invoke(
        {
            "user_id": str(uuid4()),
            "user_message": "Summarize my strengths based ONLY on my resume.",
            "career_context": {"has_active_resume": True, "verified_skills": ["Python", "FastAPI"]},
            "retrieved_evidence": [
                {
                    "chunk_id": "c1",
                    "source_type": "resume",
                    "content": "Built FastAPI microservices in Python serving 50k users.",
                }
            ],
        }
    )
    reply = res["response_markdown"].lower()
    assert "python" in reply or "fastapi" in reply
    assert "kubernetes" not in reply  # Must not hallucinate unmentioned skills
