"""Authentication and user account Pydantic schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RegisterRequest(BaseModel):
    """User registration payload."""

    email: str = Field(..., min_length=5, max_length=320)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=1, max_length=200)
    accepted_privacy_policy: bool = Field(default=True)


class LoginRequest(BaseModel):
    """User login payload."""

    email: str = Field(..., min_length=5, max_length=320)
    password: str = Field(..., min_length=1, max_length=128)


class UserResponse(BaseModel):
    """Safe public user representation (never exposes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    account_status: str
    created_at: datetime


class AuthResponse(BaseModel):
    """Auth response with user details and CSRF token."""

    user: UserResponse
    csrf_token: str
