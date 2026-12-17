"""Tests for Document Parser, Immutable Resume Vault, Career Profile, and IDOR isolation."""

import io
from collections.abc import Generator

import docx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import Base


def _make_sample_docx(text: str) -> bytes:
    doc = docx.Document()
    doc.add_heading("Ada Lovelace", level=1)
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture()
def db_session_factory() -> Generator[sessionmaker[Session]]:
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
    yield factory
    app.dependency_overrides.clear()


def test_immutable_resume_versioning_and_idor(db_session_factory: sessionmaker[Session]) -> None:
    client_a = TestClient(app)
    client_b = TestClient(app)

    # Register User A & User B
    reg_a = client_a.post(
        "/api/v1/auth/register",
        json={"email": "a@example.com", "password": "Password123!", "full_name": "User A"},
    )
    assert reg_a.status_code == 201
    client_a.headers["X-CSRF-Token"] = reg_a.json()["csrf_token"]

    reg_b = client_b.post(
        "/api/v1/auth/register",
        json={"email": "b@example.com", "password": "Password123!", "full_name": "User B"},
    )
    assert reg_b.status_code == 201
    client_b.headers["X-CSRF-Token"] = reg_b.json()["csrf_token"]

    # 1. Spoofed PDF magic bytes must be rejected
    bad_upload = client_a.post(
        "/api/v1/resumes",
        files={"file": ("malware.pdf", b"MZ\x90\x00not-a-pdf", "application/pdf")},
    )
    assert bad_upload.status_code == 400

    # 2. Upload v1 DOCX (original)
    docx_v1 = _make_sample_docx("Python, FastAPI, PostgreSQL engineer.")
    res_v1 = client_a.post(
        "/api/v1/resumes",
        files={
            "file": (
                "ada_v1.docx",
                docx_v1,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"label": "Backend Resume"},
    )
    assert res_v1.status_code == 201
    v1 = res_v1.json()
    assert v1["version_number"] == 1
    assert v1["version_type"] == "original"
    assert "Python, FastAPI, PostgreSQL" in v1["extracted_content"]["raw_text"]

    # 3. Upload v2 DOCX under same document_id (user_updated)
    docx_v2 = _make_sample_docx("Python, FastAPI, PostgreSQL, LangGraph engineer.")
    res_v2 = client_a.post(
        "/api/v1/resumes",
        files={
            "file": (
                "ada_v2.docx",
                docx_v2,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"document_id": v1["document_id"]},
    )
    assert res_v2.status_code == 201
    v2 = res_v2.json()
    assert v2["version_number"] == 2
    assert v2["version_type"] == "user_updated"

    # 4. Both versions remain intact and profile default points to v2
    versions = client_a.get("/api/v1/resumes").json()
    assert len(versions) == 2
    profile = client_a.get("/api/v1/profile").json()
    assert profile["default_resume_version_id"] == v2["id"]

    # 5. Cross-tenant IDOR: User B cannot view User A's resume version
    idor_res = client_b.get(f"/api/v1/resumes/{v1['id']}")
    assert idor_res.status_code == 404

    # 6. Add verified profile fact
    fact_res = client_a.post(
        "/api/v1/profile/facts",
        json={
            "category": "skill",
            "structured_value": {"name": "LangGraph", "level": "intermediate"},
            "evidence_reference": "Built multi-agent workflow",
        },
    )
    assert fact_res.status_code == 201
    facts = client_a.get("/api/v1/profile").json()["facts"]
    assert any(
        f["structured_value"].get("name") == "LangGraph" and f["source_type"] == "user_entered"
        for f in facts
    )
    assert any(f["source_type"] == "resume_extracted" for f in facts)

    # 7. Rename resume display_name without altering immutable content_hash, and block IDOR
    rename_res = client_a.patch(
        f"/api/v1/resumes/{v1['id']}",
        json={"display_name": "Backend Engineer Master"},
    )
    assert rename_res.status_code == 200
    assert rename_res.json()["display_name"] == "Backend Engineer Master"
    assert rename_res.json()["content_hash"] == v1["content_hash"]

    idor_rename = client_b.patch(
        f"/api/v1/resumes/{v1['id']}",
        json={"display_name": "Hacked Name"},
    )
    assert idor_rename.status_code == 404
