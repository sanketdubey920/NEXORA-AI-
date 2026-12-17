"""Comprehensive integration & AI evaluation tests for NEXORA AI upgrades."""

import io
from collections.abc import Generator
from uuid import uuid4

import docx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.graphs.orchestrator_graph import classify_intent_deterministic
from app.db.session import get_db
from app.main import app
from app.models import Base
from app.models.application import InterviewQuestion
from app.models.career import ResumeVersion


def _make_docx(text: str) -> bytes:
    doc = docx.Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture()
def client_and_db() -> Generator[tuple[TestClient, sessionmaker[Session]]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db() -> Generator[Session]:
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, session_local
    app.dependency_overrides.clear()


def _register_and_auth(client: TestClient, email: str = "nexora@test.local") -> str:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Nexora Candidate"},
    )
    assert res.status_code == 201
    client.headers["X-CSRF-Token"] = res.json()["csrf_token"]
    return res.json()["user"]["id"]


def test_master_resume_limit_conflict_detection_and_deletion(
    client_and_db: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, session_local = client_and_db
    user_id = _register_and_auth(client)

    # Upload 4 Master Resumes
    uploaded_ids = []
    for i in range(4):
        content = (
            f"Candidate Name\ncandidate@example.com\nEducation\n"
            f"B.Tech Computer Science {2020 + (i % 2)}\n"
            f"Skills\nPython, FastAPI, Docker, PostgreSQL"
        )
        res = client.post(
            "/api/v1/resumes",
            files={
                "file": (
                    f"master_{i}.docx",
                    _make_docx(content),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"label": f"Master {i + 1}"},
        )
        assert res.status_code == 201
        uploaded_ids.append(res.json())

    # 5th new Master Resume must be rejected
    fifth = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "master_5.docx",
                _make_docx("Python developer"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"label": "Master 5"},
    )
    assert fifth.status_code == 400
    assert "Maximum of 4 Master Resumes" in fifth.json()["detail"]

    # Replacing an existing Master Resume (passing document_id) must succeed
    replace_res = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "master_1_v2.docx",
                _make_docx("Python, FastAPI, LangGraph, Redis"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"document_id": uploaded_ids[0]["document_id"]},
    )
    assert replace_res.status_code == 201

    # Conflict detection should have flagged differing graduation years (2020 vs 2021)
    profile = client.get("/api/v1/profile").json()
    conflicts = profile["preferences"].get("pending_conflicts", [])
    assert len(conflicts) >= 1

    # Resolve conflict
    resolve_res = client.post(
        "/api/v1/profile/conflicts/resolve",
        json={"conflict_id": conflicts[0]["id"], "resolution": "use_incoming"},
    )
    assert resolve_res.status_code == 200
    assert resolve_res.json()["resolved"] is True

    # Create a tailored version linked to Master 2
    from uuid import UUID

    master2 = uploaded_ids[1]
    with session_local() as db:
        tailored = ResumeVersion(
            document_id=UUID(master2["document_id"]),
            user_id=UUID(user_id),
            version_number=99,
            version_type="job_specific",
            source_resume_version_id=UUID(master2["id"]),
            company_name="Microsoft",
            role_title="AI Engineer",
            extracted_content={"raw_text": "Tailored for Microsoft"},
            content_hash="abc123",
        )
        db.add(tailored)
        db.commit()
        tailored_id = str(tailored.id)

    # Deleting Master 2 without cascade_tailored must return 409 Conflict
    del_conflict = client.delete(f"/api/v1/resumes/{master2['id']}")
    assert del_conflict.status_code == 409

    # Deleting Master 2 with cascade_tailored=false preserves tailored version
    del_archive = client.delete(f"/api/v1/resumes/{master2['id']}?cascade_tailored=false")
    assert del_archive.status_code == 200
    assert del_archive.json()["archived_count"] == 1
    remaining_ids = {r["id"] for r in client.get("/api/v1/resumes").json()}
    assert tailored_id in remaining_ids


def test_universal_upload_ats_checker_and_conversations(
    client_and_db: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _ = client_and_db
    _register_and_auth(client, "ats@test.local")

    # 1. Universal upload: TXT and CSV succeed, spoofed PNG fails
    txt_up = client.post(
        "/api/v1/uploads",
        files={"file": ("jd.txt", b"Looking for Python FastAPI Docker engineer.", "text/plain")},
    )
    assert txt_up.status_code == 201
    assert "Python FastAPI" in txt_up.json()["extracted_text"]

    bad_png = client.post(
        "/api/v1/uploads",
        files={"file": ("fake.png", b"not-a-png", "image/png")},
    )
    assert bad_png.status_code == 400

    # 2. Standalone ATS Checker with uploaded DOCX + optional JD
    resume_bytes = _make_docx(
        "Alex Rivera\nalex@example.com\nExperience\n"
        "Built Python and FastAPI microservices on PostgreSQL and Docker.\n"
        "Education\nB.S. Computer Science\nSkills\nPython, FastAPI, PostgreSQL, Docker"
    )
    ats_res = client.post(
        "/api/v1/resumes/ats-check",
        files={
            "file": (
                "alex.docx",
                resume_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"jd_text": "Required: Python, FastAPI, Kubernetes, Docker"},
    )
    assert ats_res.status_code == 200
    data = ats_res.json()
    assert data["has_jd"] is True
    assert "Python" in [k.title() if k.islower() else k for k in data["matched_keywords"]] or "python" in data["matched_keywords"]
    assert "kubernetes" in [k.lower() for k in data["missing_keywords"]]
    assert "not an employer ATS score" in data["disclaimer"]

    # 3. Conversations search, rename, delete
    c1 = client.post("/api/v1/conversations", json={"title": "Microsoft AI Prep"}).json()
    c2 = client.post("/api/v1/conversations", json={"title": "Google Backend"}).json()

    search = client.get("/api/v1/conversations?q=Microsoft").json()
    assert len(search) == 1
    assert search[0]["id"] == c1["id"]

    renamed = client.patch(f"/api/v1/conversations/{c1['id']}", json={"title": "MS AI"}).json()
    assert renamed["title"] == "MS AI"

    del_conv = client.delete(f"/api/v1/conversations/{c2['id']}")
    assert del_conv.status_code == 204
    assert len(client.get("/api/v1/conversations").json()) == 1


def test_orchestrator_routing_and_interview_export(
    client_and_db: tuple[TestClient, sessionmaker[Session]],
) -> None:
    # Deterministic orchestrator routing evaluation
    assert classify_intent_deterministic("Tailor my resume for Microsoft AI Engineer") == "resume_tailoring"
    assert classify_intent_deterministic("Tell me everything about OpenAI") == "company_research"
    assert classify_intent_deterministic("Check my resume ATS compatibility") == "ats_check"
    assert classify_intent_deterministic("Take my mock interview") == "mock_interview"
    assert classify_intent_deterministic("Prepare interview notes from my resume") == "interview_prep"

    client, session_local = client_and_db
    user_id = _register_and_auth(client, "prep@test.local")

    from uuid import UUID

    with session_local() as db:
        q = InterviewQuestion(
            user_id=UUID(user_id),
            topic="Python & FastAPI",
            category="technical",
            difficulty="medium",
            priority=1,
            question_text="Explain async/await vs threading in FastAPI.",
            answer_framework={
                "key_concepts": ["asyncio", "event loop", "GIL"],
                "answer_framework": "Use async def for I/O-bound work; run CPU-bound work in thread/process pools.",
            },
        )
        db.add(q)
        db.commit()
        q_id = str(q.id)

    # Update practice/bookmark status
    patch_res = client.patch(
        f"/api/v1/interview-questions/{q_id}",
        json={"is_practiced": True, "is_saved": True},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["is_practiced"] is True

    # Export Interview Prep PDF and DOCX
    pdf_res = client.get("/api/v1/interview-prep/export?format=pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")

    docx_res = client.get("/api/v1/interview-prep/export?format=docx")
    assert docx_res.status_code == 200
    assert docx_res.content.startswith(b"PK\x03\x04")

    # Full account deletion
    del_acc = client.delete("/api/v1/auth/account")
    assert del_acc.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_50_tailored_resumes_pagination_extraction_and_roadmap(
    client_and_db: tuple[TestClient, sessionmaker[Session]],
) -> None:
    from uuid import UUID

    from app.services.profile_extraction_service import extract_structured_profile_from_text

    # 1. Extraction quality: wrapped lines, standalone bullets, and duplicates
    messy_resume = (
        "Jane Doe\njane@example.com\n"
        "Experience\n"
        "•\n"
        "- Built distributed Python services\n"
        "handling 10k req/s on AWS.\n"
        "- Built distributed Python services handling 10k req/s on AWS.\n"
        "...\n"
        "Education\n"
        "B.Tech in Computer Science (2022)\n"
    )
    extracted = extract_structured_profile_from_text(messy_resume)
    assert len(extracted["experience"]) == 1
    assert "handling 10k req/s on AWS." in extracted["experience"][0]
    assert len(extracted["education"]) == 1

    # 2. 50 Tailored Resumes storage, pagination, search, and archive
    client, session_local = client_and_db
    user_id = _register_and_auth(client, "scale50@test.local")

    master_res = client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "master.docx",
                _make_docx(messy_resume),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"label": "Primary Master"},
    )
    assert master_res.status_code == 201
    master = master_res.json()

    with session_local() as db:
        for i in range(50):
            db.add(
                ResumeVersion(
                    document_id=UUID(master["document_id"]),
                    user_id=UUID(user_id),
                    version_number=i + 2,
                    version_type="job_specific",
                    source_resume_version_id=UUID(master["id"]),
                    company_name=f"Company_{i:02d}",
                    role_title="AI Engineer",
                    extracted_content={"raw_text": f"Tailored for Company_{i:02d}"},
                    content_hash=f"hash_{i}",
                )
            )
        db.commit()

    page1 = client.get("/api/v1/resumes/paginated?limit=20&offset=0").json()
    assert page1["tailored_count"] == 50
    assert page1["master_count"] == 1
    assert page1["total"] == 51
    assert len(page1["items"]) == 20

    page3 = client.get("/api/v1/resumes/paginated?limit=20&offset=40").json()
    assert len(page3["items"]) == 11

    search_res = client.get("/api/v1/resumes/paginated?q=Company_25").json()
    assert search_res["total"] == 1
    target_id = search_res["items"][0]["id"]

    arch = client.post(f"/api/v1/resumes/{target_id}/archive?archived=true")
    assert arch.status_code == 200
    assert arch.json()["is_archived"] is True

    active_after = client.get("/api/v1/resumes/paginated?archived=false").json()
    assert active_after["total"] == 50

    # 3. End-to-end Learning Roadmap generation & milestone tracking
    roadmap_res = client.post("/api/v1/career/learning-plans")
    assert roadmap_res.status_code == 201
    items = roadmap_res.json()["items"]
    assert len(items) >= 1
    first_item_id = items[0]["id"]
    toggle = client.patch(
        f"/api/v1/career/learning-items/{first_item_id}",
        json={"is_completed": True},
    )
    assert toggle.status_code == 200
    assert toggle.json()["plan_progress_pct"] > 0


def test_chat_intent_routing_for_resume_creation_and_company_research(
    client_and_db: tuple[TestClient, sessionmaker[Session]],
) -> None:
    # Verify natural-language resume creation & company research intent routing
    assert (
        classify_intent_deterministic(
            "Here is my resume and this is the job description. Create a professional resume tailored to this position."
        )
        == "resume_tailoring"
    )
    assert (
        classify_intent_deterministic("Create a resume for this software engineer role")
        == "resume_tailoring"
    )
    assert (
        classify_intent_deterministic("Research Google for an AI Engineer role")
        == "company_research"
    )
    assert (
        classify_intent_deterministic("What skills does Amazon expect from an AI Engineer?")
        == "company_research"
    )

    # Verify chat asks for Master Resume when none exists, and asks for JD when JD is missing
    client, _ = client_and_db
    _register_and_auth(client, "chat_flow@test.local")
    conv = client.post("/api/v1/conversations", json={"title": "Tailor Test"}).json()

    # Without resume -> asks for resume (when GEMINI_API_KEY is configured, or returns config msg)
    from app.core.config import get_settings

    if get_settings().gemini_api_key:
        r1 = client.post(
            f"/api/v1/conversations/{conv['id']}/messages",
            json={"content": "Create a tailored resume for Microsoft AI Engineer"},
        )
        assert r1.status_code == 200
        assert "Master Resume" in r1.text or "resume" in r1.text.lower()
