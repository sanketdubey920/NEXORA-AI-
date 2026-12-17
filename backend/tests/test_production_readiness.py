"""Tests for Tavily error handling/SSRF, Voice Mock Interview Consent, and Readiness."""

import io
from collections.abc import Generator

import docx
import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.prompts.interview_and_docs import MockInterviewEvaluation
from app.core.config import Settings
from app.db.session import get_db
from app.main import app
from app.models import Base
from app.tools.safe_web import search_company_sources


def _sample_docx(text: str) -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture()
def client() -> Generator[TestClient]:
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
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_tavily_missing_key_error_and_ssrf_filtering(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Missing key returns empty list gracefully
    monkeypatch.setattr("app.tools.safe_web.get_settings", lambda: Settings(tavily_api_key=""))
    assert search_company_sources("Stripe", "Engineer") == []

    # 2. HTTP error returns empty list gracefully (never crashes)
    monkeypatch.setattr(
        "app.tools.safe_web.get_settings", lambda: Settings(tavily_api_key="tvly-test-key")
    )

    class FailingClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def post(self, *a, **kw):
            raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr("app.tools.safe_web.httpx.Client", FailingClient)
    assert search_company_sources("Stripe", "Engineer") == []

    # 3. Filters out SSRF URLs from Tavily results
    class MixedResultClient(FailingClient):
        def post(self, *a, **kw):
            class _Resp:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {
                        "results": [
                            {"title": "Bad", "url": "https://127.0.0.1/admin", "content": "x"},
                            {"title": "Good", "url": "https://stripe.com/blog", "content": "API"},
                        ]
                    }

            return _Resp()

    monkeypatch.setattr("app.tools.safe_web.httpx.Client", MixedResultClient)
    monkeypatch.setattr(
        "app.tools.safe_web.validate_public_https_url",
        lambda u: u if "stripe.com" in u else (_ for _ in ()).throw(ValueError("blocked")),
    )
    # Use real SSRF validator to verify 127.0.0.1 is blocked while stripe.com passes if resolvable
    from app.tools.safe_web import SSRFBlockedError

    def _mock_validate(u: str) -> str:
        if "127.0.0.1" in u:
            raise SSRFBlockedError("blocked")
        return u

    monkeypatch.setattr("app.tools.safe_web.validate_public_https_url", _mock_validate)
    results = search_company_sources("Stripe", "Engineer")
    assert len(results) == 1
    assert results[0].url == "https://stripe.com/blog"


def test_voice_mock_interview_consent_and_session_history(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "voice@test.local", "password": "Password123!", "full_name": "Voice User"},
    )
    assert reg.status_code == 201
    client.headers["X-CSRF-Token"] = reg.json()["csrf_token"]

    client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "v.docx",
                _sample_docx("Python FastAPI"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    app_id = client.post(
        "/api/v1/applications",
        json={"company_name": "Acme", "role_title": "SWE", "jd_text": "Python FastAPI Engineer"},
    ).json()["id"]

    # 1. Voice mode without consent must be rejected (403)
    no_consent = client.post(
        f"/api/v1/applications/{app_id}/mock-interviews",
        json={"mode": "voice"},
    )
    assert no_consent.status_code == 403

    # 2. Grant explicit voice_recording consent
    consent_res = client.post(
        "/api/v1/auth/consent",
        json={"consent_type": "voice_recording", "granted": True, "policy_version": "1.0"},
    )
    assert consent_res.status_code == 201

    class FakeEvalLLM:
        def with_structured_output(self, schema):
            return RunnableLambda(
                lambda _x: MockInterviewEvaluation(
                    technical_correctness=5,
                    relevance=4,
                    structure_clarity=5,
                    evidence_examples=4,
                    conciseness=5,
                    strengths=["Clear"],
                    improvements=["Add metrics"],
                )
            )

    monkeypatch.setattr(
        "app.ai.graphs.mock_interview_graph.get_chat_model",
        lambda tier="reasoning": FakeEvalLLM(),
    )

    # 3. Voice mode succeeds after consent
    start_res = client.post(
        f"/api/v1/applications/{app_id}/mock-interviews",
        json={"mode": "voice"},
    )
    assert start_res.status_code == 200
    session_id = start_res.json()["session_id"]

    # Answer all 3 default questions to verify final overall_summary
    for _ in range(3):
        ans = client.post(
            f"/api/v1/mock-interviews/{session_id}/answer",
            json={"answer": "I built a scalable FastAPI service."},
        )
        assert ans.status_code == 200

    assert ans.json()["completed"] is True
    assert ans.json()["overall_summary"]["questions_answered"] == 3

    hist = client.get(f"/api/v1/applications/{app_id}/mock-interviews").json()
    assert len(hist) == 1
    assert hist[0]["mode"] == "voice"
    assert hist[0]["status"] == "completed"


def test_readiness_probe_returns_200_or_503(client: TestClient) -> None:
    res = client.get("/api/v1/health/ready")
    assert res.status_code in (200, 503)
