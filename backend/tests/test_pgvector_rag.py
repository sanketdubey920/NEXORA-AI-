"""Tests for PostgreSQL + pgvector RAG Foundation, LangChain loaders, and Alembic migrations."""

import os
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alembic import command
from app.ai.rag.loaders import (
    load_job_description_documents,
    load_profile_fact_documents,
    load_resume_version_documents,
)
from app.ai.rag.pipeline import index_documents_to_pgvector, retrieve_relevant_chunks
from app.models import (
    Base,
    CareerProfile,
    DocumentChunk,
    JobApplication,
    JobDescription,
    ProfileFact,
    ResumeDocument,
    ResumeVersion,
    User,
)


class _DeterministicFakeEmbeddings:
    """768-dim deterministic embeddings for isolated unit tests."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        vec = [0.0] * 768
        lower = text.lower()
        if "python" in lower or "fastapi" in lower:
            vec[0] = 1.0
        if "kubernetes" in lower or "aws" in lower:
            vec[1] = 1.0
        if vec[0] == 0.0 and vec[1] == 0.0:
            vec[2] = 1.0
        return vec


def test_rag_loaders_for_all_career_sources() -> None:
    uid = uuid4()
    doc_id = uuid4()
    ver_id = uuid4()
    prof_id = uuid4()
    app_id = uuid4()

    version = ResumeVersion(
        id=ver_id,
        document_id=doc_id,
        user_id=uid,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Python FastAPI engineer with PostgreSQL."},
        content_hash="a" * 64,
    )
    profile = CareerProfile(
        id=prof_id,
        user_id=uid,
        display_name="Ada",
        summary="Backend systems builder.",
    )
    facts = [
        ProfileFact(
            id=uuid4(),
            profile_id=prof_id,
            user_id=uid,
            category="skill",
            structured_value={"name": "pgvector"},
            source_type="user_entered",
            verification_status="verified",
        ),
        ProfileFact(
            id=uuid4(),
            profile_id=prof_id,
            user_id=uid,
            category="skill",
            structured_value={"name": "UnverifiedSkill"},
            source_type="resume_extracted",
            verification_status="pending_review",
        ),
    ]
    application = JobApplication(
        id=app_id,
        user_id=uid,
        company_name="Acme",
        role_title="Platform Engineer",
        selected_resume_version_id=ver_id,
    )
    jd = JobDescription(
        id=uuid4(),
        application_id=app_id,
        user_id=uid,
        original_text="Seeking Python and pgvector experience.",
    )

    res_docs = load_resume_version_documents(version)
    fact_docs = load_profile_fact_documents(profile, facts)
    jd_docs = load_job_description_documents(jd, application)

    assert len(res_docs) == 1
    assert res_docs[0].metadata["version_id"] == str(ver_id)
    assert len(fact_docs) == 2  # summary + 1 verified fact (pending_review excluded)
    assert len(jd_docs) == 1
    assert jd_docs[0].metadata["source_type"] == "job_description"


def test_index_documents_enforces_user_isolation_and_dimensions() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()

    user_a = User(email="a@rag.test", password_hash="not-a-secret-hash", full_name="A")  # noqa: S106
    db.add(user_a)
    db.flush()

    doc = ResumeDocument(user_id=user_a.id, label="Main")
    db.add(doc)
    db.flush()

    ver = ResumeVersion(
        document_id=doc.id,
        user_id=user_a.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Built FastAPI + Python + pgvector backend."},
        content_hash="b" * 64,
    )
    db.add(ver)
    db.commit()

    docs = load_resume_version_documents(ver)
    saved = index_documents_to_pgvector(
        db=db,
        user_id=user_a.id,
        documents=docs,
        embeddings_model=_DeterministicFakeEmbeddings(),
    )
    assert len(saved) == 1
    assert saved[0].version_id == ver.id
    assert len(db.scalars(select(DocumentChunk)).all()) == 1

    # Cross-tenant indexing attempt must raise PermissionError
    with pytest.raises(PermissionError):
        index_documents_to_pgvector(
            db=db,
            user_id=uuid4(),
            documents=docs,
            embeddings_model=_DeterministicFakeEmbeddings(),
        )


def test_alembic_offline_upgrade_and_downgrade(capsys: pytest.CaptureFixture[str]) -> None:
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head", sql=True)
    up_sql = capsys.readouterr().out
    assert "CREATE EXTENSION IF NOT EXISTS vector" in up_sql
    assert "USING hnsw" in up_sql
    assert "ENABLE ROW LEVEL SECURITY" in up_sql
    assert "trg_resume_versions_immutable" in up_sql

    command.downgrade(cfg, "0001_initial_schema:base", sql=True)
    down_sql = capsys.readouterr().out
    assert "DROP TABLE document_chunks" in down_sql
    assert "DROP EXTENSION IF EXISTS vector" in down_sql


# ---------------------------------------------------------------------------
# Live PostgreSQL + pgvector Integration Tests (require TEST_DATABASE_URL)
# ---------------------------------------------------------------------------
_TEST_PG_URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.mark.skipif(
    not _TEST_PG_URL.startswith("postgresql"),
    reason="Live PostgreSQL + pgvector instance not configured (set TEST_DATABASE_URL).",
)
def test_live_postgres_pgvector_migrations_and_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", _TEST_PG_URL)
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    engine = create_engine(_TEST_PG_URL)
    with engine.connect() as conn:
        pg_ver = conn.execute(text("SELECT version();")).scalar()
        assert pg_ver and "PostgreSQL 16" in pg_ver
        ext = conn.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector';")
        ).scalar()
        assert ext == "vector"

    db = sessionmaker(bind=engine)()
    user_a = User(
        email=f"pg-a-{uuid4()}@test.local",
        password_hash="not-a-secret-hash",  # noqa: S106
        full_name="PG A",
    )
    user_b = User(
        email=f"pg-b-{uuid4()}@test.local",
        password_hash="not-a-secret-hash",  # noqa: S106
        full_name="PG B",
    )
    db.add_all([user_a, user_b])
    db.flush()

    doc_a = ResumeDocument(user_id=user_a.id, label="A")
    doc_b = ResumeDocument(user_id=user_b.id, label="B")
    db.add_all([doc_a, doc_b])
    db.flush()

    ver_a = ResumeVersion(
        document_id=doc_a.id,
        user_id=user_a.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Python FastAPI engineer"},
        content_hash="c" * 64,
    )
    ver_b = ResumeVersion(
        document_id=doc_b.id,
        user_id=user_b.id,
        version_number=1,
        version_type="original",
        extracted_content={"raw_text": "Python FastAPI Kubernetes engineer"},
        content_hash="d" * 64,
    )
    db.add_all([ver_a, ver_b])
    db.commit()

    embedder = _DeterministicFakeEmbeddings()
    index_documents_to_pgvector(db, user_a.id, load_resume_version_documents(ver_a), embedder)
    index_documents_to_pgvector(db, user_b.id, load_resume_version_documents(ver_b), embedder)

    # 1. Actual pgvector cosine similarity + metadata filtering
    hits_a = retrieve_relevant_chunks(
        db, user_a.id, "Python FastAPI", embedder, source_types=["resume"], version_id=ver_a.id
    )
    assert len(hits_a) == 1
    assert hits_a[0].version_id == ver_a.id
    assert "Kubernetes" not in hits_a[0].content

    # 2. Verify PostgreSQL Row-Level Security (RLS) using a non-superuser role
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rls_test_role') THEN
                        CREATE ROLE rls_test_role NOLOGIN;
                    END IF;
                END $$;
                GRANT USAGE ON SCHEMA public TO rls_test_role;
                GRANT SELECT ON document_chunks, resume_versions TO rls_test_role;
                """
            )
        )
        conn.execute(text("SET LOCAL ROLE rls_test_role;"))
        conn.execute(
            text("SELECT set_config('app.current_user_id', :uid, true);"),
            {"uid": str(user_a.id)},
        )
        rows_for_a = (
            conn.execute(text("SELECT user_id::text FROM document_chunks;")).scalars().all()
        )
        assert len(rows_for_a) == 1
        assert rows_for_a[0] == str(user_a.id)

        conn.execute(
            text("SELECT set_config('app.current_user_id', :uid, true);"),
            {"uid": str(user_b.id)},
        )
        rows_for_b = (
            conn.execute(text("SELECT user_id::text FROM document_chunks;")).scalars().all()
        )
        assert len(rows_for_b) == 1
        assert rows_for_b[0] == str(user_b.id)
