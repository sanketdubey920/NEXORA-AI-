"""Independent Security & Tavily Audit Tests (Rate Limiting, CORS, SSE Auth, Tavily)."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.rate_limit import _FALLBACK_BUCKETS, RateLimitRule
from app.db.session import get_db
from app.main import app, rate_limiter
from app.models import Base
from app.tools.safe_web import search_company_sources


@pytest.fixture()
def client() -> Generator[TestClient]:
    _FALLBACK_BUCKETS.clear()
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
    _FALLBACK_BUCKETS.clear()


def test_cors_blocks_untrusted_origin_and_allows_configured(client: TestClient) -> None:
    good = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert good.headers.get("access-control-allow-origin") == "http://localhost:3000"

    evil = client.options(
        "/api/v1/health",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert evil.headers.get("access-control-allow-origin") is None


def test_sse_endpoint_requires_authentication(client: TestClient) -> None:
    res = client.post(
        "/api/v1/conversations/00000000-0000-0000-0000-000000000001/messages",
        json={"content": "Hello"},
    )
    assert res.status_code == 401


def test_rate_limiter_enforces_429(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _FALLBACK_BUCKETS.clear()
    tight_rule = RateLimitRule(category="test_tight", max_requests=3, window_seconds=60)
    monkeypatch.setattr(
        "app.main.classify_rate_limit_rule",
        lambda _path: tight_rule,
    )
    # Force fallback or isolated redis key check
    monkeypatch.setattr(rate_limiter, "_redis_url", "redis://localhost:6399/0")
    monkeypatch.setattr(rate_limiter, "_client", None)
    for _ in range(3):
        res = client.get("/health")
        assert res.status_code == 200
    blocked = client.get("/health")
    assert blocked.status_code == 429
    assert "Rate limit exceeded" in blocked.json()["detail"]
    _FALLBACK_BUCKETS.clear()


def test_tavily_invalid_key_malformed_and_valid_citations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.tools.safe_web.get_settings",
        lambda: Settings(tavily_api_key="tvly-invalid-key"),
    )

    # 1. Invalid API key (HTTP 401 from Tavily) -> handled gracefully without crash
    class UnauthorizedClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def post(self, *a, **kw):
            import httpx

            req = httpx.Request("POST", "https://api.tavily.com/search")
            resp = httpx.Response(401, request=req)
            raise httpx.HTTPStatusError("Unauthorized", request=req, response=resp)

    monkeypatch.setattr("app.tools.safe_web.httpx.Client", UnauthorizedClient)
    assert search_company_sources("Stripe", "Engineer") == []

    # 2. Malformed JSON response -> handled gracefully
    class MalformedClient(UnauthorizedClient):
        def post(self, *a, **kw):
            class _Resp:
                def raise_for_status(self):
                    pass

                def json(self):
                    return ["unexpected-list-instead-of-dict"]

            return _Resp()

    monkeypatch.setattr("app.tools.safe_web.httpx.Client", MalformedClient)
    assert search_company_sources("Stripe", "Engineer") == []

    # 3. Valid Tavily response preserves URL, title, snippet, and published_date
    class ValidClient(UnauthorizedClient):
        def post(self, *a, **kw):
            class _Resp:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {
                        "results": [
                            {
                                "title": "Stripe Engineering Blog",
                                "url": "https://stripe.com/blog/engineering",
                                "content": "Distributed payment systems.",
                                "published_date": "2026-11-01",
                            }
                        ]
                    }

            return _Resp()

    monkeypatch.setattr("app.tools.safe_web.httpx.Client", ValidClient)
    monkeypatch.setattr("app.tools.safe_web.validate_public_https_url", lambda u: u)
    items = search_company_sources("Stripe", "Engineer")
    assert len(items) == 1
    assert items[0].url == "https://stripe.com/blog/engineering"
    assert items[0].published_date == "2026-11-01"
    assert items[0].title == "Stripe Engineering Blog"
