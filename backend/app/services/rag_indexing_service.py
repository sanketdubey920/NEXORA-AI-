"""Service for indexing career documents into pgvector and retrieving scoped evidence."""

import hashlib
import logging
import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.rag.loaders import (
    load_job_description_documents,
    load_profile_fact_documents,
    load_resume_version_documents,
)
from app.ai.rag.pipeline import (
    RetrievedChunk,
    index_documents_to_pgvector,
    retrieve_relevant_chunks,
)
from app.ai.providers import has_active_llm_key
from app.core.config import get_settings
from app.models.application import JobApplication, JobDescription
from app.models.career import CareerProfile, ProfileFact, ResumeVersion

logger = logging.getLogger("career_agent")


def _can_embed(db: Session, embeddings_model: Any | None) -> bool:
    if embeddings_model is not None:
        return True
    dialect = db.bind.dialect.name if db.bind is not None else ""
    return dialect == "postgresql" and has_active_llm_key(get_settings())


def index_resume_version(
    db: Session,
    version: ResumeVersion,
    embeddings_model: Any | None = None,
) -> int:
    """Index an immutable ResumeVersion into pgvector if embeddings are configured."""
    if not _can_embed(db, embeddings_model):
        return 0
    docs = load_resume_version_documents(version)
    chunks = index_documents_to_pgvector(db, version.user_id, docs, embeddings_model)
    return len(chunks)


def index_profile_facts(
    db: Session,
    profile: CareerProfile,
    facts: list[ProfileFact],
    embeddings_model: Any | None = None,
) -> int:
    """Index verified CareerProfile and ProfileFact entries into pgvector."""
    if not _can_embed(db, embeddings_model):
        return 0
    docs = load_profile_fact_documents(profile, facts)
    chunks = index_documents_to_pgvector(db, profile.user_id, docs, embeddings_model)
    return len(chunks)


def index_job_description(
    db: Session,
    jd: JobDescription,
    application: JobApplication,
    embeddings_model: Any | None = None,
) -> int:
    """Index a JobDescription into pgvector."""
    if not _can_embed(db, embeddings_model):
        return 0
    docs = load_job_description_documents(jd, application)
    chunks = index_documents_to_pgvector(db, jd.user_id, docs, embeddings_model)
    return len(chunks)


def _deduplicate_chunks(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Remove duplicate or near-identical chunks while preserving order."""
    seen: set[str] = set()
    unique: list[RetrievedChunk] = []
    for chunk in chunks:
        norm = re.sub(r"\s+", " ", chunk.content.strip().lower())
        digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        if digest not in seen:
            seen.add(digest)
            unique.append(chunk)
    return unique


def _lexical_fallback_retrieve(
    db: Session,
    user_id: UUID,
    query: str,
    selected_resume_version_id: UUID | None,
    application_id: UUID | None,
    k_per_source: int,
) -> list[RetrievedChunk]:
    """Section-aware lexical fallback retrieval when pgvector/embeddings are unavailable."""
    query_tokens = {t for t in re.findall(r"[a-zA-Z0-9+#.-]{2,}", query.lower())}
    candidates: list[RetrievedChunk] = []

    def _score_text(text: str) -> float:
        if not query_tokens:
            return 0.5
        doc_tokens = set(re.findall(r"[a-zA-Z0-9+#.-]{2,}", text.lower()))
        overlap = len(query_tokens & doc_tokens)
        return round(min(1.0, 0.25 + (overlap / max(1, len(query_tokens))) * 0.75), 4)

    # 1. Selected or latest resume sections
    resume: ResumeVersion | None = None
    if selected_resume_version_id is not None:
        resume = db.scalar(
            select(ResumeVersion).where(
                ResumeVersion.id == selected_resume_version_id,
                ResumeVersion.user_id == user_id,
            )
        )
    if resume is None:
        resume = db.scalar(
            select(ResumeVersion)
            .where(ResumeVersion.user_id == user_id)
            .order_by(ResumeVersion.created_at.desc())
        )
    if resume is not None:
        for idx, doc in enumerate(load_resume_version_documents(resume)):
            candidates.append(
                RetrievedChunk(
                    chunk_id=resume.id,
                    content=doc.page_content,
                    source_type="resume",
                    source_id=resume.id,
                    document_id=resume.document_id,
                    version_id=resume.id,
                    chunk_index=idx,
                    metadata=dict(doc.metadata),
                    score=_score_text(doc.page_content),
                )
            )

    # 2. Verified ProfileFacts
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    facts = list(
        db.scalars(
            select(ProfileFact).where(
                ProfileFact.user_id == user_id,
                ProfileFact.verification_status == "verified",
            )
        )
    )
    if profile is not None and facts:
        for idx, doc in enumerate(load_profile_fact_documents(profile, facts)):
            src_id = UUID(str(doc.metadata["source_id"]))
            candidates.append(
                RetrievedChunk(
                    chunk_id=src_id,
                    content=doc.page_content,
                    source_type="profile_fact",
                    source_id=src_id,
                    document_id=profile.id,
                    version_id=None,
                    chunk_index=idx,
                    metadata=dict(doc.metadata),
                    score=_score_text(doc.page_content),
                )
            )

    # 3. Active application JD if scoped
    if application_id is not None:
        app_row = db.scalar(
            select(JobApplication).where(
                JobApplication.id == application_id,
                JobApplication.user_id == user_id,
            )
        )
        jd_row = db.scalar(
            select(JobDescription).where(
                JobDescription.application_id == application_id,
                JobDescription.user_id == user_id,
            )
        )
        if app_row is not None and jd_row is not None:
            for idx, doc in enumerate(load_job_description_documents(jd_row, app_row)):
                candidates.append(
                    RetrievedChunk(
                        chunk_id=jd_row.id,
                        content=doc.page_content[:2000],
                        source_type="job_description",
                        source_id=jd_row.id,
                        document_id=app_row.id,
                        version_id=None,
                        chunk_index=idx,
                        metadata=dict(doc.metadata),
                        score=_score_text(doc.page_content),
                    )
                )

    candidates.sort(key=lambda c: c.score, reverse=True)
    return _deduplicate_chunks(candidates)[: max(k_per_source * 2, 6)]


def retrieve_application_evidence(
    db: Session,
    user_id: UUID,
    query: str,
    selected_resume_version_id: UUID | None = None,
    embeddings_model: Any | None = None,
    k_per_source: int = 4,
    application_id: UUID | None = None,
    min_score: float = 0.1,
) -> list[RetrievedChunk]:
    """Retrieve user-isolated, deduplicated evidence across resume, facts, and active JD."""
    if not _can_embed(db, embeddings_model):
        return _lexical_fallback_retrieve(
            db=db,
            user_id=user_id,
            query=query,
            selected_resume_version_id=selected_resume_version_id,
            application_id=application_id,
            k_per_source=k_per_source,
        )

    results: list[RetrievedChunk] = []
    if selected_resume_version_id is not None:
        results.extend(
            retrieve_relevant_chunks(
                db=db,
                user_id=user_id,
                query=query,
                embeddings_model=embeddings_model,
                k=k_per_source,
                source_types=["resume"],
                version_id=selected_resume_version_id,
            )
        )
    else:
        results.extend(
            retrieve_relevant_chunks(
                db=db,
                user_id=user_id,
                query=query,
                embeddings_model=embeddings_model,
                k=k_per_source,
                source_types=["resume"],
            )
        )

    results.extend(
        retrieve_relevant_chunks(
            db=db,
            user_id=user_id,
            query=query,
            embeddings_model=embeddings_model,
            k=k_per_source,
            source_types=["profile_fact"],
        )
    )

    if application_id is not None:
        jd_chunks = retrieve_relevant_chunks(
            db=db,
            user_id=user_id,
            query=query,
            embeddings_model=embeddings_model,
            k=2,
            source_types=["job_description"],
        )
        results.extend(c for c in jd_chunks if c.document_id == application_id)

    filtered = [c for c in results if c.score >= min_score]
    return _deduplicate_chunks(filtered)
