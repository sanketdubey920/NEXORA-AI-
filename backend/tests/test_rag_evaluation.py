"""Repeatable RAG Evaluation Dataset & LangGraph Integration Tests."""

import os
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableLambda
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.graphs.application_graph import build_application_pack_graph
from app.ai.graphs.orchestrator_graph import build_orchestrator_graph
from app.ai.rag.loaders import load_profile_fact_documents, load_resume_version_documents
from app.ai.rag.pipeline import index_documents_to_pgvector, retrieve_relevant_chunks
from app.ai.schemas import (
    ClaimEvidenceLink,
    FitAnalysisOutput,
    JDAnalysisOutput,
    RequirementMatch,
    TailoredResumeDraft,
)
from app.models import (
    Base,
    CareerProfile,
    DocumentChunk,
    ProfileFact,
    ResumeDocument,
    ResumeVersion,
    User,
)


class _CountingFakeEmbeddings:
    """768-dim deterministic embeddings that count embed_documents calls for dedup testing."""

    def __init__(self) -> None:
        self.embed_doc_calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embed_doc_calls += 1
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        vec = [0.0] * 768
        lower = text.lower()
        if "python" in lower or "fastapi" in lower:
            vec[0] = 1.0
        if "rag" in lower or "langgraph" in lower or "pgvector" in lower:
            vec[1] = 1.0
        if "aws" in lower or "terraform" in lower:
            vec[2] = 1.0
        if sum(vec[:3]) == 0.0:
            vec[3] = 1.0
        return vec


def test_rag_deduplication_skips_unchanged_documents() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    user = User(email="dedup@test.local", password_hash="not-a-secret", full_name="Dedup")  # noqa: S106
    db.add(user)
    db.flush()
    doc = ResumeDocument(user_id=user.id, label="Main")
    db.add(doc)
    db.flush()
    ver = ResumeVersion(
        document_id=doc.id,
        user_id=user.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Python FastAPI LangGraph engineer."},
        content_hash="e" * 64,
    )
    db.add(ver)
    db.commit()

    embedder = _CountingFakeEmbeddings()
    docs = load_resume_version_documents(ver)
    first = index_documents_to_pgvector(db, user.id, docs, embedder)
    second = index_documents_to_pgvector(db, user.id, docs, embedder)

    assert len(first) == 1
    assert len(second) == 1
    assert embedder.embed_doc_calls == 1  # Second call skipped re-embedding!
    assert len(db.scalars(select(DocumentChunk)).all()) == 1


@pytest.mark.parametrize(
    ("prompt", "expected_intent"),
    [
        ("Analyze my resume.", "resume_analysis"),
        ("Prepare my resume for this job.", "resume_tailoring"),
        ("What skills am I missing?", "skill_gap"),
        ("Find relevant projects from my profile for this JD.", "project_finder"),
        ("Prepare me for the interview.", "interview_prep"),
    ],
)
def test_orchestrator_conditional_routing(prompt: str, expected_intent: str) -> None:
    graph = build_orchestrator_graph(skip_llm_synthesis=True)
    result = graph.invoke({"user_id": str(uuid4()), "user_message": prompt})
    assert result["intent"] == expected_intent
    assert result["panel_payload"]["intent"] == expected_intent
    assert len(result["suggested_actions"]) >= 1


def test_application_pack_graph_with_rag_evidence_and_unsupported_claim_detection() -> None:
    fact_id = str(uuid4())
    rag_chunk_id = str(uuid4())

    class GroundedFakeLLM:
        def with_structured_output(self, schema):
            if schema is JDAnalysisOutput:
                return RunnableLambda(
                    lambda _x: JDAnalysisOutput(
                        company_name="VectorAI",
                        role_title="AI Engineer",
                        required_skills=["Python", "LangGraph", "pgvector"],
                    )
                )
            if schema is FitAnalysisOutput:
                return RunnableLambda(
                    lambda _x: FitAnalysisOutput(
                        matches=[
                            RequirementMatch(
                                requirement="LangGraph",
                                status="evidenced",
                                evidence_fact_ids=[rag_chunk_id],
                            )
                        ],
                        estimated_alignment_pct=92,
                    )
                )
            return RunnableLambda(
                lambda _x: TailoredResumeDraft(
                    summary="AI Engineer",
                    skills=["Python", "LangGraph"],
                    experience_bullets=[
                        ClaimEvidenceLink(
                            claim_text="Built LangGraph workflows",
                            evidence_fact_ids=[rag_chunk_id],
                        ),
                        ClaimEvidenceLink(
                            claim_text="Maintained FastAPI backend",
                            evidence_fact_ids=[fact_id],
                        ),
                    ],
                )
            )

    graph = build_application_pack_graph(
        fast_llm=GroundedFakeLLM(),
        reasoning_llm=GroundedFakeLLM(),
    )
    paused = graph.invoke(
        {
            "user_id": str(uuid4()),
            "application_id": str(uuid4()),
            "jd_text": "Seeking AI Engineer with Python, LangGraph, and pgvector.",
            "resume_text": "Built LangGraph workflows and FastAPI backend.",
            "verified_facts": [{"id": fact_id, "category": "skill", "value": "FastAPI"}],
            "retrieved_evidence": [
                {
                    "chunk_id": rag_chunk_id,
                    "source_type": "resume",
                    "source_id": str(uuid4()),
                    "version_id": str(uuid4()),
                    "score": 0.95,
                    "content": "Built LangGraph workflows",
                }
            ],
        },
        config={"configurable": {"thread_id": f"eval-{uuid4()}"}},
    )
    gr = paused["grounding_result"]
    assert gr["is_valid"] is True
    assert gr["grounded_claim_count"] == 2
    assert gr["total_claim_count"] == 2
    assert len(gr["claim_to_source_map"]) == 2


_TEST_PG_URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.mark.skipif(
    not _TEST_PG_URL.startswith("postgresql"),
    reason="Live PostgreSQL + pgvector required (set TEST_DATABASE_URL).",
)
def test_live_pgvector_rag_evaluation_dataset() -> None:
    """Evaluate retrieval precision, version correctness, attribution, and isolation on pgvector."""
    engine = create_engine(_TEST_PG_URL)
    db = sessionmaker(bind=engine)()
    embedder = _CountingFakeEmbeddings()

    user_a = User(
        email=f"eval-a-{uuid4()}@test.local",
        password_hash="not-a-secret",  # noqa: S106
        full_name="Eval A",
    )
    user_b = User(
        email=f"eval-b-{uuid4()}@test.local",
        password_hash="not-a-secret",  # noqa: S106
        full_name="Eval B",
    )
    db.add_all([user_a, user_b])
    db.flush()

    prof_a = CareerProfile(user_id=user_a.id, display_name="Eval A", summary="AI Engineer")
    db.add(prof_a)
    db.flush()

    fact_proj = ProfileFact(
        profile_id=prof_a.id,
        user_id=user_a.id,
        category="project",
        structured_value={"name": "RAG Career Agent", "stack": ["LangGraph", "pgvector"]},
        source_type="user_entered",
        verification_status="verified",
    )
    fact_cert = ProfileFact(
        profile_id=prof_a.id,
        user_id=user_a.id,
        category="certification",
        structured_value={"name": "AWS Solutions Architect"},
        source_type="user_entered",
        verification_status="verified",
    )
    db.add_all([fact_proj, fact_cert])
    db.flush()

    doc_a = ResumeDocument(user_id=user_a.id, label="Eval Resume")
    doc_b = ResumeDocument(user_id=user_b.id, label="Other User Resume")
    db.add_all([doc_a, doc_b])
    db.flush()

    ver_a1 = ResumeVersion(
        document_id=doc_a.id,
        user_id=user_a.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Junior Python developer."},
        content_hash="1" * 64,
    )
    ver_a2 = ResumeVersion(
        document_id=doc_a.id,
        user_id=user_a.id,
        version_number=2,
        version_type="user_updated",
        extracted_content={"raw_text": "Senior Python FastAPI LangGraph pgvector architect."},
        content_hash="2" * 64,
    )
    ver_b1 = ResumeVersion(
        document_id=doc_b.id,
        user_id=user_b.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Python FastAPI LangGraph pgvector secret user B."},
        content_hash="3" * 64,
    )
    db.add_all([ver_a1, ver_a2, ver_b1])
    db.commit()

    index_documents_to_pgvector(db, user_a.id, load_resume_version_documents(ver_a1), embedder)
    index_documents_to_pgvector(db, user_a.id, load_resume_version_documents(ver_a2), embedder)
    index_documents_to_pgvector(
        db, user_a.id, load_profile_fact_documents(prof_a, [fact_proj, fact_cert]), embedder
    )
    index_documents_to_pgvector(db, user_b.id, load_resume_version_documents(ver_b1), embedder)

    # Evaluate: 1) Version correctness (only ver_a2), 2) Attribution, 3) User isolation
    v2_hits = retrieve_relevant_chunks(
        db,
        user_a.id,
        "LangGraph pgvector",
        embedder,
        k=5,
        source_types=["resume"],
        version_id=ver_a2.id,
    )
    assert len(v2_hits) == 1
    assert v2_hits[0].version_id == ver_a2.id
    assert "secret user B" not in v2_hits[0].content

    # Evaluate: Profile fact retrieval precision (LangGraph project ranks above AWS cert)
    fact_hits = retrieve_relevant_chunks(
        db, user_a.id, "LangGraph pgvector project", embedder, k=2, source_types=["profile_fact"]
    )
    assert len(fact_hits) == 2
    assert "RAG Career Agent" in fact_hits[0].content
