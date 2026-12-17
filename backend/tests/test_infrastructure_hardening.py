"""Tests for Redis Rate Limiting, PostgresSaver Checkpointing, S3 Storage, and Global CSRF."""

import os
from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from langgraph.types import Command
from redis import Redis
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.checkpointer import _get_postgres_checkpointer, get_langgraph_checkpointer
from app.ai.graphs.application_graph import build_application_pack_graph
from app.ai.schemas import (
    ClaimEvidenceLink,
    FitAnalysisOutput,
    JDAnalysisOutput,
    RequirementMatch,
    TailoredResumeDraft,
)
from app.core.config import Settings
from app.core.rate_limit import RateLimitRule, RedisSlidingWindowRateLimiter
from app.db.session import get_db
from app.main import app
from app.models import Base
from app.services.storage_service import ObjectStorageService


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


def test_global_csrf_enforcement_on_mutations(client: TestClient) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "csrf@test.local", "password": "Password123!", "full_name": "CSRF User"},
    )
    assert reg.status_code == 201
    valid_csrf = reg.json()["csrf_token"]

    # Negative: POST /profile/facts without X-CSRF-Token must fail with 403
    no_csrf = client.post(
        "/api/v1/profile/facts",
        json={"category": "skill", "structured_value": {"name": "Python"}},
    )
    assert no_csrf.status_code == 403

    # Negative: Tampered X-CSRF-Token on PATCH /profile must fail with 403
    bad_csrf = client.patch(
        "/api/v1/profile",
        headers={"X-CSRF-Token": "tampered-token"},
        json={"summary": "Tampered"},
    )
    assert bad_csrf.status_code == 403

    # Negative: Missing X-CSRF-Token on SSE POST /conversations must fail with 403
    no_csrf_conv = client.post("/api/v1/conversations", json={"title": "Test"})
    assert no_csrf_conv.status_code == 403

    # Positive: Valid X-CSRF-Token succeeds across POST and PATCH
    good_fact = client.post(
        "/api/v1/profile/facts",
        headers={"X-CSRF-Token": valid_csrf},
        json={"category": "skill", "structured_value": {"name": "Python"}},
    )
    assert good_fact.status_code == 201

    good_patch = client.patch(
        "/api/v1/profile",
        headers={"X-CSRF-Token": valid_csrf},
        json={"summary": "Updated safely"},
    )
    assert good_patch.status_code == 200


def test_redis_fail_closed_policy_raises_when_unreachable() -> None:
    from redis.exceptions import RedisError

    limiter = RedisSlidingWindowRateLimiter(
        redis_url="redis://localhost:6399/0",
        fail_open=False,
    )
    with pytest.raises(RedisError):
        limiter.check_allowed("user-1", RateLimitRule("auth", 5, 60))


def test_object_storage_s3_presigned_url_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    stored: dict[str, bytes] = {}

    class FakeS3Client:
        def head_bucket(self, Bucket: str):
            return {}

        def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str):
            stored[Key] = Body

        def get_object(self, Bucket: str, Key: str):
            class _Body:
                def __init__(self, b: bytes):
                    self._b = b

                def read(self) -> bytes:
                    return self._b

            return {"Body": _Body(stored[Key])}

        def generate_presigned_url(self, op: str, Params: dict, ExpiresIn: int) -> str:
            return f"https://r2.example.com/{Params['Bucket']}/{Params['Key']}?exp={ExpiresIn}"

    cfg = Settings(
        s3_endpoint_url="https://account.r2.cloudflarestorage.com",
        s3_access_key_id="test-access",
        s3_secret_access_key="test-secret",  # noqa: S106
        s3_bucket_name="private-resumes",
    )
    storage = ObjectStorageService(settings=cfg)
    monkeypatch.setattr(storage, "_s3_client", lambda: FakeS3Client())

    storage.put_private_bytes("users/1/resumes/test.pdf", b"%PDF-1.4", "application/pdf")
    assert storage.get_private_bytes("users/1/resumes/test.pdf") == b"%PDF-1.4"
    url = storage.generate_presigned_download_url(
        "users/1/resumes/test.pdf", expires_in_seconds=300
    )
    assert url.startswith("https://r2.example.com/private-resumes/")
    assert "exp=300" in url


_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/0")


def _redis_available() -> bool:
    try:
        r = Redis.from_url(_REDIS_URL, socket_connect_timeout=1.0)
        return bool(r.ping())
    except Exception:
        return False


@pytest.mark.skipif(not _redis_available(), reason="Live Redis server not reachable.")
def test_live_redis_shared_rate_limit_across_instances() -> None:
    subject = f"shared-test-{uuid4()}"
    rule = RateLimitRule(category="shared_test", max_requests=4, window_seconds=30)

    # Simulate two separate backend worker processes
    worker_1 = RedisSlidingWindowRateLimiter(redis_url=_REDIS_URL, fail_open=False)
    worker_2 = RedisSlidingWindowRateLimiter(redis_url=_REDIS_URL, fail_open=False)

    assert worker_1.check_allowed(subject, rule)[0] is True
    assert worker_2.check_allowed(subject, rule)[0] is True
    assert worker_1.check_allowed(subject, rule)[0] is True
    assert worker_2.check_allowed(subject, rule)[0] is True

    # 5th request on worker_1 must be blocked because state is shared in Redis
    allowed, count = worker_1.check_allowed(subject, rule)
    assert allowed is False
    assert count == 5


_TEST_PG_URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.mark.skipif(
    not _TEST_PG_URL.startswith("postgresql"),
    reason="Live PostgreSQL required (set TEST_DATABASE_URL).",
)
def test_live_postgres_langgraph_checkpoint_persists_across_restarts() -> None:
    class FakeLLM:
        def with_structured_output(self, schema):
            if schema is JDAnalysisOutput:
                return RunnableLambda(
                    lambda _x: JDAnalysisOutput(
                        company_name="PersistCo",
                        role_title="SWE",
                        required_skills=["Python"],
                    )
                )
            if schema is FitAnalysisOutput:
                return RunnableLambda(
                    lambda _x: FitAnalysisOutput(
                        matches=[
                            RequirementMatch(
                                requirement="Python",
                                status="evidenced",
                                evidence_fact_ids=["f1"],
                            )
                        ],
                        estimated_alignment_pct=90,
                    )
                )
            return RunnableLambda(
                lambda _x: TailoredResumeDraft(
                    summary="SWE",
                    skills=["Python"],
                    experience_bullets=[
                        ClaimEvidenceLink(claim_text="Python APIs", evidence_fact_ids=["f1"])
                    ],
                )
            )

    thread_id = f"persist-{uuid4()}"
    _get_postgres_checkpointer.cache_clear()
    saver_before_restart = get_langgraph_checkpointer(_TEST_PG_URL)

    graph1 = build_application_pack_graph(
        fast_llm=FakeLLM(), reasoning_llm=FakeLLM(), checkpointer=saver_before_restart
    )
    paused = graph1.invoke(
        {
            "user_id": str(uuid4()),
            "application_id": str(uuid4()),
            "jd_text": "Python Engineer",
            "resume_text": "Python",
            "verified_facts": [{"id": "f1", "category": "skill", "value": "Python"}],
        },
        config={"configurable": {"thread_id": thread_id}},
    )
    assert "__interrupt__" in paused

    # Simulate backend process restart by clearing lru_cache & building new PostgresSaver
    _get_postgres_checkpointer.cache_clear()
    saver_after_restart = get_langgraph_checkpointer(_TEST_PG_URL)
    graph2 = build_application_pack_graph(
        fast_llm=FakeLLM(), reasoning_llm=FakeLLM(), checkpointer=saver_after_restart
    )
    resumed = graph2.invoke(
        Command(resume={"approved": True}),
        config={"configurable": {"thread_id": thread_id}},
    )
    assert resumed["user_approved"] is True
    assert resumed["current_step"] == "approved"


def _s3_available() -> bool:
    import socket

    try:
        with socket.create_connection(("localhost", 9000), timeout=1.0):
            return True
    except OSError:
        return False


@pytest.mark.skipif(not _s3_available(), reason="Live S3-compatible server not reachable on :9000.")
def test_live_s3_private_object_storage_and_presigned_download() -> None:
    import httpx

    settings = Settings(
        s3_endpoint_url="http://localhost:9000",
        s3_access_key_id=os.environ.get("TEST_S3_KEY", "seaweedadmin"),
        s3_secret_access_key=os.environ.get("TEST_S3_SECRET", "seaweedsecret"),
        s3_bucket_name="career-agent-test",
        s3_region="us-east-1",
    )
    storage = ObjectStorageService(settings=settings)
    object_key = f"tests/{uuid4()}/resume.pdf"
    payload = b"%PDF-1.4\n%Live S3 private storage test\n"

    storage.put_private_bytes(object_key, payload, "application/pdf")
    fetched = storage.get_private_bytes(object_key)
    assert fetched == payload

    presigned_url = storage.generate_presigned_download_url(object_key, expires_in_seconds=120)
    assert "X-Amz-Signature=" in presigned_url

    resp = httpx.get(presigned_url, timeout=5.0)
    assert resp.status_code == 200
    assert resp.content == payload
