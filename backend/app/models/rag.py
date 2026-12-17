"""pgvector-backed RAG document chunk ORM model with strict user isolation."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin

EMBEDDING_DIMENSIONS = 768


class DocumentChunk(Base, UUIDPrimaryKeyMixin):
    """Vector-indexed text chunk for user-isolated LangChain RAG retrieval."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("user_id", "source_id", "chunk_index", name="uq_chunk_user_source_idx"),
        Index("idx_chunks_user_source_type", "user_id", "source_type"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # resume | profile_fact | job_description | company_research | interview_prep
    source_id: Mapped[UUID] = mapped_column(Uuid, index=True, nullable=False)
    document_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    version_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("resume_versions.id", ondelete="CASCADE"), index=True, nullable=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(), "sqlite"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
