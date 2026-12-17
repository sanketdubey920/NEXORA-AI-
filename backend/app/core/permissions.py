"""Authorization, ownership enforcement, and PostgreSQL RLS session helpers."""

from uuid import UUID

from fastapi import HTTPException, status


def assert_record_ownership(record_user_id: UUID, current_user_id: UUID) -> None:
    """Enforce strict tenant isolation on every user-owned record."""
    if record_user_id != current_user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resource not found.",
        )
