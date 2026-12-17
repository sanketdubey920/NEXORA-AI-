"""Authentication routes: register, login, refresh, logout, and current user."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.security import generate_csrf_token, verify_csrf_token
from app.db.session import get_db
from app.models.user import ConsentRecord, User
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserResponse
from app.services.auth_service import (
    authenticate_user,
    register_user,
    revoke_session,
    rotate_refresh_session,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, access: str, refresh: str, csrf: str) -> None:
    cfg = get_settings()
    response.set_cookie(
        key="access_token",
        value=access,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        max_age=cfg.access_token_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        max_age=cfg.refresh_token_expire_days * 86400,
        path=f"{cfg.api_v1_prefix}/auth",
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf,
        httponly=False,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        max_age=cfg.refresh_token_expire_days * 86400,
        path="/",
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Create a new user account and set HttpOnly session cookies."""
    user, access, refresh = register_user(db, payload)
    csrf = generate_csrf_token()
    _set_auth_cookies(response, access, refresh, csrf)
    return AuthResponse(user=UserResponse.model_validate(user), csrf_token=csrf)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Authenticate an existing user and set HttpOnly session cookies."""
    user, access, refresh = authenticate_user(db, payload.email, payload.password)
    csrf = generate_csrf_token()
    _set_auth_cookies(response, access, refresh, csrf)
    return AuthResponse(user=UserResponse.model_validate(user), csrf_token=csrf)


@router.post("/refresh", response_model=AuthResponse)
def refresh_session(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Rotate refresh token and issue a fresh access token (CSRF-protected)."""
    csrf_cookie = request.cookies.get("csrf_token")
    csrf_header = request.headers.get("X-CSRF-Token")
    if not verify_csrf_token(csrf_cookie, csrf_header):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid CSRF token.",
        )

    raw_refresh = request.cookies.get("refresh_token")
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token.",
        )

    user, new_access, new_refresh = rotate_refresh_session(db, raw_refresh)
    new_csrf = generate_csrf_token()
    _set_auth_cookies(response, new_access, new_refresh, new_csrf)
    return AuthResponse(user=UserResponse.model_validate(user), csrf_token=new_csrf)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Revoke refresh session and clear auth cookies."""
    revoke_session(db, request.cookies.get("refresh_token"))
    cfg = get_settings()
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path=f"{cfg.api_v1_prefix}/auth")
    response.delete_cookie("csrf_token", path="/")


@router.get("/me", response_model=UserResponse)
def me(current_user: Annotated[User, Depends(get_current_user)]):
    """Return the currently authenticated user's profile."""
    return UserResponse.model_validate(current_user)


class ConsentRequest(BaseModel):
    consent_type: Literal["data_processing", "web_research", "voice_recording"]
    granted: bool
    policy_version: str = "1.0"


@router.post("/consent", status_code=status.HTTP_201_CREATED)
def record_consent(
    payload: ConsentRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Record explicit user consent (e.g., before voice mock interviews)."""
    record = ConsentRecord(
        user_id=current_user.id,
        consent_type=payload.consent_type,
        granted=payload.granted,
        policy_version=payload.policy_version,
    )
    db.add(record)
    db.commit()
    return {
        "id": str(record.id),
        "consent_type": record.consent_type,
        "granted": record.granted,
        "policy_version": record.policy_version,
    }


@router.delete("/account", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Permanently delete the user account, all career data, and private storage files."""
    from app.services.storage_service import ObjectStorageService

    user_id_str = str(current_user.id)
    db.delete(current_user)
    db.commit()
    try:
        ObjectStorageService().delete_user_prefix(user_id_str)
    except Exception as exc:
        import logging

        logging.getLogger(__name__).warning("Failed to purge storage for %s: %s", user_id_str, exc)
    cfg = get_settings()
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path=f"{cfg.api_v1_prefix}/auth")
    response.delete_cookie("csrf_token", path="/")
