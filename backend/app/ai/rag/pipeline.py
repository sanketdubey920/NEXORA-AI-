"""User-isolated RAG ingestion, pgvector storage, semantic retrieval, and attribution."""

import hashlib
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.providers import get_embeddings_model
from app.core.config import get_settings
from app.models.rag import EMBEDDING_DIMENSIONS, DocumentChunk

SourceType = Literal[
    "resume",
    "profile_fact",
    "job_description",
    "company_research",
    "interview_prep",
]


@dataclass(frozen=True)
class ChunkMetadata:
    """Strict tenant-scoped metadata attached to every RAG chunk."""

    user_id: str
    source_type: SourceType
    document_id: str
    version_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "user_id": self.user_id,
            "source_type": self.source_type,
            "document_id": self.document_id,
        }
        if self.version_id is not None:
            data["version_id"] = self.version_id
        return data


@dataclass(frozen=True)
class RetrievedChunk:
    """Retrieved RAG chunk with explicit source attribution and similarity score."""

    chunk_id: UUID
    content: str
    source_type: str
    source_id: UUID
    document_id: UUID | None
    version_id: UUID | None
    chunk_index: int
    metadata: dict[str, Any]
    score: float


def split_career_document(
    text: str,
    metadata: ChunkMetadata,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
) -> list[Document]:
    """Split career document text into LangChain Documents with mandatory user_id metadata."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_text(text)
    base_meta = metadata.to_dict()
    return [
        Document(
            page_content=chunk,
            metadata={**base_meta, "chunk_index": idx},
        )
        for idx, chunk in enumerate(chunks)
        if chunk.strip()
    ]


def index_documents_to_pgvector(
    db: Session,
    user_id: UUID,
    documents: list[Document],
    embeddings_model: Any | None = None,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
) -> list[DocumentChunk]:
    """Split, embed, and persist LangChain Documents into PostgreSQL + pgvector."""
    if not documents:
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    split_docs = splitter.split_documents(documents)
    if not split_docs:
        return []

    embedder = embeddings_model or get_embeddings_model()

    # Check existing (source_id -> ordered content_hashes) to avoid re-embedding unchanged docs
    source_ids = {
        UUID(str(d.metadata["source_id"])) for d in split_docs if "source_id" in d.metadata
    }
    docs_by_source: dict[str, list[Document]] = {}
    for d in split_docs:
        docs_by_source.setdefault(str(d.metadata["source_id"]), []).append(d)

    changed_source_ids: set[UUID] = set()
    docs_to_embed: list[Document] = []
    for src_str, src_docs in docs_by_source.items():
        src_uuid = UUID(src_str)
        new_hashes = [hashlib.sha256(d.page_content.encode("utf-8")).hexdigest() for d in src_docs]
        existing_hashes = list(
            db.scalars(
                select(DocumentChunk.content_hash)
                .where(DocumentChunk.user_id == user_id, DocumentChunk.source_id == src_uuid)
                .order_by(DocumentChunk.chunk_index.asc())
            )
        )
        if existing_hashes == new_hashes:
            continue
        changed_source_ids.add(src_uuid)
        docs_to_embed.extend(src_docs)

    if not docs_to_embed:
        return list(
            db.scalars(
                select(DocumentChunk).where(
                    DocumentChunk.user_id == user_id,
                    DocumentChunk.source_id.in_(source_ids),
                )
            )
        )

    texts = [d.page_content for d in docs_to_embed]
    vectors: list[list[float]] = embedder.embed_documents(texts)

    if changed_source_ids:
        db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.user_id == user_id,
                DocumentChunk.source_id.in_(changed_source_ids),
            )
        )

    saved: list[DocumentChunk] = []
    per_source_counter: dict[str, int] = {}
    for doc, vec in zip(docs_to_embed, vectors, strict=True):
        if len(vec) != EMBEDDING_DIMENSIONS:
            raise ValueError(f"Expected {EMBEDDING_DIMENSIONS}-dim embedding, got {len(vec)}.")
        meta = dict(doc.metadata)
        if str(meta.get("user_id")) != str(user_id):
            raise PermissionError("Document metadata user_id does not match authenticated user.")

        src_key = str(meta["source_id"])
        idx = per_source_counter.get(src_key, 0)
        per_source_counter[src_key] = idx + 1

        chunk_row = DocumentChunk(
            user_id=user_id,
            source_type=str(meta["source_type"]),
            source_id=UUID(src_key),
            document_id=UUID(str(meta["document_id"])) if meta.get("document_id") else None,
            version_id=UUID(str(meta["version_id"])) if meta.get("version_id") else None,
            chunk_index=idx,
            content=doc.page_content,
            content_hash=hashlib.sha256(doc.page_content.encode("utf-8")).hexdigest(),
            chunk_metadata=meta,
            embedding=vec,
        )
        db.add(chunk_row)
        saved.append(chunk_row)

    db.commit()
    return saved


def retrieve_relevant_chunks(
    db: Session,
    user_id: UUID,
    query: str,
    embeddings_model: Any | None = None,
    k: int = 5,
    source_types: list[SourceType] | None = None,
    version_id: UUID | None = None,
) -> list[RetrievedChunk]:
    """Perform user-isolated pgvector cosine similarity retrieval with source attribution."""
    embedder = embeddings_model or get_embeddings_model()
    query_vec: list[float] = embedder.embed_query(query)

    distance_expr = DocumentChunk.embedding.cosine_distance(query_vec)
    stmt = (
        select(DocumentChunk, distance_expr.label("distance"))
        .where(DocumentChunk.user_id == user_id)
        .order_by(distance_expr.asc())
        .limit(k)
    )
    if source_types:
        stmt = stmt.where(DocumentChunk.source_type.in_(source_types))
    if version_id is not None:
        stmt = stmt.where(DocumentChunk.version_id == version_id)

    rows = db.execute(stmt).all()
    return [
        RetrievedChunk(
            chunk_id=chunk.id,
            content=chunk.content,
            source_type=chunk.source_type,
            source_id=chunk.source_id,
            document_id=chunk.document_id,
            version_id=chunk.version_id,
            chunk_index=chunk.chunk_index,
            metadata=chunk.chunk_metadata,
            score=max(0.0, 1.0 - float(distance)),
        )
        for chunk, distance in rows
    ]


def get_pgvector_store(collection_name: str = "career_knowledge"):
    """Return a LangChain PGVector store backed by PostgreSQL + pgvector."""
    from langchain_postgres import PGVector

    cfg = get_settings()
    embeddings = get_embeddings_model(cfg)
    return PGVector(
        embeddings=embeddings,
        collection_name=collection_name,
        connection=cfg.database_url,
        use_jsonb=True,
    )


def retrieve_for_user(
    vector_store: Any,
    user_id: UUID,
    query: str,
    k: int = 5,
    source_type: SourceType | None = None,
) -> list[Document]:
    """Perform similarity search strictly filtered to the authenticated user's chunks."""
    metadata_filter: dict[str, Any] = {"user_id": str(user_id)}
    if source_type is not None:
        metadata_filter["source_type"] = source_type

    return vector_store.similarity_search(query, k=k, filter=metadata_filter)
