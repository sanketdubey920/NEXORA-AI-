"""Authentication, session rotation, and audit logging service."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.career import CareerProfile
from app.models.user import AuditLog, ConsentRecord, User, UserSession
from app.schemas.auth import RegisterRequest


def register_user(db: Session, payload: RegisterRequest) -> tuple[User, str, str]:
    """Register a new user, create their default CareerProfile, and issue tokens."""
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        account_status="active",
        last_login_at=datetime.now(UTC),
    )
    db.add(user)
    db.flush()

    profile = CareerProfile(
        user_id=user.id,
        profile_name="Primary",
        display_name=user.full_name,
    )
    db.add(profile)

    if payload.accepted_privacy_policy:
        db.add(
            ConsentRecord(
                user_id=user.id,
                consent_type="data_processing",
                granted=True,
                policy_version="1.0",
            )
        )

    access_token, refresh_token = _create_session_tokens(db, user.id)
    db.add(
        AuditLog(
            user_id=user.id,
            action="register",
            resource_type="user",
            resource_id=str(user.id),
            safe_metadata={},
        )
    )
    db.commit()
    db.refresh(user)
    return user, access_token, refresh_token


def authenticate_user(db: Session, email: str, password: str) -> tuple[User, str, str]:
    """Verify credentials and issue fresh access + refresh tokens."""
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if user.account_status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is not active.",
        )

    user.last_login_at = datetime.now(UTC)
    access_token, refresh_token = _create_session_tokens(db, user.id)
    db.add(
        AuditLog(
            user_id=user.id,
            action="login",
            resource_type="user",
            resource_id=str(user.id),
            safe_metadata={},
        )
    )
    db.commit()
    db.refresh(user)
    return user, access_token, refresh_token


def rotate_refresh_session(db: Session, raw_refresh_token: str) -> tuple[User, str, str]:
    """Validate and rotate a refresh token session."""
    try:
        payload = decode_token(raw_refresh_token, expected_type="refresh")
        user_id = UUID(payload["sub"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        ) from exc

    token_hash = hash_token(raw_refresh_token)
    session = db.scalar(
        select(UserSession).where(
            UserSession.refresh_token_hash == token_hash,
            UserSession.user_id == user_id,
        )
    )
    now = datetime.now(UTC)
    expires_at = session.expires_at if session else None
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)

    if session is None or session.revoked_at is not None or (expires_at and expires_at < now):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or revoked.",
        )

    user = db.scalar(select(User).where(User.id == user_id, User.account_status == "active"))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")

    session.revoked_at = now
    new_access, new_refresh = _create_session_tokens(db, user.id)
    db.commit()
    return user, new_access, new_refresh


def revoke_session(db: Session, raw_refresh_token: str | None) -> None:
    """Revoke a refresh token session on logout."""
    if not raw_refresh_token:
        return
    token_hash = hash_token(raw_refresh_token)
    session = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == token_hash))
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()


def _create_session_tokens(db: Session, user_id: UUID) -> tuple[str, str]:
    cfg = get_settings()
    access_token = create_access_token(user_id, settings=cfg)
    raw_refresh, refresh_hash = create_refresh_token(user_id, settings=cfg)
    db.add(
        UserSession(
            user_id=user_id,
            refresh_token_hash=refresh_hash,
            expires_at=datetime.now(UTC) + timedelta(days=cfg.refresh_token_expire_days),
        )
    )
    return access_token, raw_refresh
