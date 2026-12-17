"""Integration tests for Applications, Conversations, SSE Streaming, and IDOR isolation."""

import io
from collections.abc import Generator

import docx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.db.session import get_db
from app.main import app
from app.models import Base


def _sample_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.add_paragraph("Senior Python Engineer with FastAPI experience.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture()
def isolated_clients() -> Generator[tuple[TestClient, TestClient]]:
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
    with TestClient(app) as client_a, TestClient(app) as client_b:
        yield client_a, client_b
    app.dependency_overrides.clear()


def test_applications_and_conversations_idor_and_sse(
    isolated_clients: tuple[TestClient, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_a, client_b = isolated_clients

    # Register two users
    reg_a = client_a.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "Password123!", "full_name": "Alice"},
    )
    assert reg_a.status_code == 201
    client_a.headers["X-CSRF-Token"] = reg_a.json()["csrf_token"]

    reg_b = client_b.post(
        "/api/v1/auth/register",
        json={"email": "bob@example.com", "password": "Password123!", "full_name": "Bob"},
    )
    assert reg_b.status_code == 201
    client_b.headers["X-CSRF-Token"] = reg_b.json()["csrf_token"]

    # Cannot create application without a resume
    no_res = client_a.post(
        "/api/v1/applications",
        json={
            "company_name": "Acme",
            "role_title": "Backend Engineer",
            "jd_text": "Looking for Python and FastAPI experience.",
        },
    )
    assert no_res.status_code == 400

    # Upload resume for Alice
    up_res = client_a.post(
        "/api/v1/resumes",
        files={
            "file": (
                "alice.docx",
                _sample_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up_res.status_code == 201
    resume_id = up_res.json()["id"]

    # Create application pinned to Alice's resume
    app_res = client_a.post(
        "/api/v1/applications",
        json={
            "company_name": "Acme Corp",
            "role_title": "Backend Engineer",
            "jd_text": "Looking for Python and FastAPI experience.",
        },
    )
    assert app_res.status_code == 201
    app_data = app_res.json()
    assert app_data["selected_resume_version_id"] == resume_id

    # IDOR: Bob cannot read or patch Alice's application
    assert client_b.get(f"/api/v1/applications/{app_data['id']}").status_code == 404
    assert (
        client_b.patch(
            f"/api/v1/applications/{app_data['id']}",
            json={"status": "applied"},
        ).status_code
        == 404
    )

    # Conversation creation & SSE streaming (offline deterministic fallback)
    monkeypatch.setattr(
        "app.api.routes.conversations.get_settings",
        lambda: Settings(gemini_api_key=""),
    )
    conv_res = client_a.post("/api/v1/conversations", json={"title": "Acme Prep"})
    assert conv_res.status_code == 201
    conv_id = conv_res.json()["id"]

    stream_res = client_a.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "Analyze my fit for Acme Corp"},
    )
    assert stream_res.status_code == 200
    assert "event: tool_status" in stream_res.text
    assert "event: token" in stream_res.text
    assert "event: done" in stream_res.text

    # IDOR: Bob cannot read or post to Alice's conversation
    assert client_b.get(f"/api/v1/conversations/{conv_id}/messages").status_code == 404
    assert (
        client_b.post(
            f"/api/v1/conversations/{conv_id}/messages",
            json={"content": "Steal context"},
        ).status_code
        == 404
    )


def test_chat_intent_routing_and_public_web_search_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.ai.graphs.orchestrator_graph import classify_intent_deterministic
    from app.tools.safe_web import search_public_web

    assert (
        classify_intent_deterministic("Modify my resume for this job description: Python FastAPI")
        == "resume_tailoring"
    )
    assert (
        classify_intent_deterministic("Search the web for Stripe engineering stack")
        == "company_research"
    )

    class FakeResp:
        def __init__(self, payload: object, status_code: int = 200) -> None:
            self._payload = payload
            self.status_code = status_code

        def json(self) -> object:
            return self._payload

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def get(self, url: str, params: dict | None = None):
            if "wikipedia.org" in url:
                return FakeResp(
                    [
                        "Stripe",
                        ["Stripe, Inc.", "Internal Admin"],
                        ["Fintech payment infrastructure.", "Blocked local URL"],
                        ["https://en.wikipedia.org/wiki/Stripe,_Inc.", "http://127.0.0.1/admin"],
                    ]
                )
            return FakeResp(
                {
                    "Heading": "Stripe",
                    "AbstractText": "Stripe builds economic infrastructure for the internet.",
                    "AbstractURL": "https://stripe.com",
                }
            )

    monkeypatch.setattr("app.tools.safe_web.get_settings", lambda: Settings(tavily_api_key=""))
    monkeypatch.setattr("app.tools.safe_web.httpx.Client", FakeClient)
    monkeypatch.setattr(
        "app.tools.safe_web.socket.getaddrinfo",
        lambda host, port, type=0: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )

    hits = search_public_web("Stripe engineering", company_name="Stripe", role_title="Backend")
    urls = [h.url for h in hits]
    assert "https://en.wikipedia.org/wiki/Stripe,_Inc." in urls
    assert "https://stripe.com" in urls
    assert all("127.0.0.1" not in u for u in urls)
