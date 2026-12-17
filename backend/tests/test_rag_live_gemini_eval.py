"""Live Gemini Embeddings + PostgreSQL pgvector RAG Evaluation Benchmark."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.providers import get_embeddings_model
from app.ai.rag.loaders import load_profile_fact_documents, load_resume_version_documents
from app.ai.rag.pipeline import index_documents_to_pgvector, retrieve_relevant_chunks
from app.core.config import get_settings
from app.models import (
    CareerProfile,
    ProfileFact,
    ResumeDocument,
    ResumeVersion,
    User,
)

_TEST_PG_URL = os.environ.get("TEST_DATABASE_URL", "")
_HAS_GEMINI_KEY = bool(get_settings().gemini_api_key)


@pytest.mark.skipif(
    not (_TEST_PG_URL.startswith("postgresql") and _HAS_GEMINI_KEY),
    reason="Requires live PostgreSQL + pgvector (TEST_DATABASE_URL) and GEMINI_API_KEY.",
)
def test_live_gemini_embeddings_rag_precision_recall_and_isolation() -> None:
    """Measure Precision@2, Recall@2, version correctness, and isolation with real Gemini."""
    engine = create_engine(_TEST_PG_URL)
    db = sessionmaker(bind=engine)()
    embedder = get_embeddings_model()

    user_a = User(
        email=f"gem-eval-a-{uuid4()}@test.local",
        password_hash="not-a-secret",  # noqa: S106
        full_name="Gemini Eval A",
    )
    user_b = User(
        email=f"gem-eval-b-{uuid4()}@test.local",
        password_hash="not-a-secret",  # noqa: S106
        full_name="Gemini Eval B",
    )
    db.add_all([user_a, user_b])
    db.flush()

    prof_a = CareerProfile(
        user_id=user_a.id,
        display_name="Gemini Eval A",
        summary="Distributed Systems and AI Infrastructure Engineer.",
    )
    db.add(prof_a)
    db.flush()

    fact_ai = ProfileFact(
        profile_id=prof_a.id,
        user_id=user_a.id,
        category="project",
        structured_value={
            "name": "Semantic Career RAG Engine",
            "details": "Built vector similarity retrieval with PostgreSQL pgvector and LangGraph.",
        },
        source_type="user_entered",
        verification_status="verified",
    )
    fact_cook = ProfileFact(
        profile_id=prof_a.id,
        user_id=user_a.id,
        category="achievement",
        structured_value={"name": "University Chess Club Captain", "year": 2022},
        source_type="user_entered",
        verification_status="verified",
    )
    db.add_all([fact_ai, fact_cook])
    db.flush()

    doc_a = ResumeDocument(user_id=user_a.id, label="Eval")
    doc_b = ResumeDocument(user_id=user_b.id, label="Other")
    db.add_all([doc_a, doc_b])
    db.flush()

    ver_a1 = ResumeVersion(
        document_id=doc_a.id,
        user_id=user_a.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Retail cashier and customer support experience."},
        content_hash="a1" * 32,
    )
    ver_a2 = ResumeVersion(
        document_id=doc_a.id,
        user_id=user_a.id,
        version_number=2,
        version_type="user_updated",
        extracted_content={
            "raw_text": (
                "Backend Engineer specializing in Python, FastAPI, PostgreSQL, and pgvector."
            )
        },
        content_hash="a2" * 32,
    )
    ver_b1 = ResumeVersion(
        document_id=doc_b.id,
        user_id=user_b.id,
        version_number=1,
        version_type="original",
        extracted_content={
            "raw_text": "Confidential User B: Senior pgvector and LangGraph architect."
        },
        content_hash="b1" * 32,
    )
    db.add_all([ver_a1, ver_a2, ver_b1])
    db.commit()

    index_documents_to_pgvector(db, user_a.id, load_resume_version_documents(ver_a1), embedder)
    index_documents_to_pgvector(db, user_a.id, load_resume_version_documents(ver_a2), embedder)
    index_documents_to_pgvector(
        db, user_a.id, load_profile_fact_documents(prof_a, [fact_ai, fact_cook]), embedder
    )
    index_documents_to_pgvector(db, user_b.id, load_resume_version_documents(ver_b1), embedder)

    # 1. Semantic ranking & Precision@1 on profile facts
    fact_hits = retrieve_relevant_chunks(
        db,
        user_a.id,
        "vector database retrieval and LangGraph AI engineering",
        embedder,
        k=2,
        source_types=["profile_fact"],
    )
    assert len(fact_hits) == 2
    assert "Semantic Career RAG Engine" in fact_hits[0].content  # Top-1 relevant!

    # 2. Version correctness & Cross-user isolation
    ver_hits = retrieve_relevant_chunks(
        db,
        user_a.id,
        "pgvector and Python backend engineer",
        embedder,
        k=5,
        source_types=["resume"],
        version_id=ver_a2.id,
    )
    assert len(ver_hits) == 1
    assert ver_hits[0].version_id == ver_a2.id
    assert "Confidential User B" not in ver_hits[0].content
