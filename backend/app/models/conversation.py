"""Conversational UI and LangGraph workflow run ORM models."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Conversation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Chat thread shown in the left sidebar ('Previous conversations')."""

    __tablename__ = "conversations"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    application_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="SET NULL"), index=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), default="New Chat", nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    active_inspector_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class ChatMessage(Base, UUIDPrimaryKeyMixin):
    """Individual user, assistant, or system-event message in a conversation."""

    __tablename__ = "chat_messages"

    conversation_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # user | assistant | system_event
    content_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    attachment_file_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    panel_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    approval_gate: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    model_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class WorkflowRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tracks LangGraph workflow execution and HITL checkpoint status."""

    __tablename__ = "workflow_runs"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conversation_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), index=True, nullable=True
    )
    application_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("job_applications.id", ondelete="SET NULL"), index=True, nullable=True
    )
    workflow_name: Mapped[str] = mapped_column(String(64), nullable=False)
    langgraph_thread_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="running", nullable=False
    )  # running | waiting_approval | completed | failed | cancelled
    current_step: Mapped[str] = mapped_column(String(64), default="start", nullable=False)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
