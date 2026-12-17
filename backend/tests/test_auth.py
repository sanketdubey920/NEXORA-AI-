"""Integration tests for Auth endpoints (register, login, refresh rotation, logout, me)."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db
from app.main import app
from app.models import Base


@pytest.fixture()
def client() -> Generator[TestClient]:
    """Create a FastAPI TestClient backed by an isolated in-memory SQLite DB."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    testing_session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db() -> Generator[Session]:
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_register_login_refresh_logout_flow(client: TestClient) -> None:
    # 1. Register
    reg_res = client.post(
        "/api/v1/auth/register",
        json={
            "email": "Candidate@Example.com",
            "password": "StrongPassword123!",
            "full_name": "Ada Lovelace",
        },
    )
    assert reg_res.status_code == 201
    reg_data = reg_res.json()
    assert reg_data["user"]["email"] == "candidate@example.com"
    assert "password_hash" not in reg_data["user"]
    csrf_token = reg_data["csrf_token"]
    assert "access_token" in client.cookies

    # 2. Duplicate registration rejected
    dup_res = client.post(
        "/api/v1/auth/register",
        json={
            "email": "candidate@example.com",
            "password": "StrongPassword123!",
            "full_name": "Ada Lovelace",
        },
    )
    assert dup_res.status_code == 409

    # 3. Authenticated /me
    me_res = client.get("/api/v1/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["full_name"] == "Ada Lovelace"

    # 4. Refresh without CSRF header rejected
    bad_refresh = client.post("/api/v1/auth/refresh")
    assert bad_refresh.status_code == 403

    # 5. Refresh with valid CSRF header succeeds and rotates token
    good_refresh = client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf_token},
    )
    assert good_refresh.status_code == 200
    assert good_refresh.json()["csrf_token"] != csrf_token

    # 6. Logout revokes session
    logout_res = client.post("/api/v1/auth/logout")
    assert logout_res.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401

    # 7. Login with wrong password fails; correct password succeeds
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "candidate@example.com", "password": "WrongPassword123"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/v1/auth/login",
        json={"email": "candidate@example.com", "password": "StrongPassword123!"},
    )
    assert good_login.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
