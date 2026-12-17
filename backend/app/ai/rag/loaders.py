"""LangChain Document loaders for resumes, career profiles, facts, and job descriptions."""

import json
import re
from typing import Any

from langchain_core.documents import Document

from app.models.application import JobApplication, JobDescription
from app.models.career import CareerProfile, ProfileFact, ResumeVersion

_SECTION_PATTERN = re.compile(
    r"^(?:professional\s+summary|summary|profile|objective|"
    r"technical\s+skills|skills|core\s+competencies|"
    r"work\s+experience|experience|employment|"
    r"projects|selected\s+projects|key\s+projects|"
    r"education|certifications|education\s*&\s*certifications|"
    r"achievements|awards)\s*:?\s*$",
    flags=re.IGNORECASE,
)


def _split_resume_by_sections(raw_text: str) -> list[tuple[str, str]]:
    """Split raw resume text into (section_name, section_text) tuples."""
    sections: list[tuple[str, str]] = []
    current_name = "header_summary"
    current_lines: list[str] = []

    for line in raw_text.splitlines():
        stripped = line.strip()
        if _SECTION_PATTERN.match(stripped):
            if current_lines:
                sections.append((current_name, "\n".join(current_lines).strip()))
            current_name = re.sub(r"[^a-z]+", "_", stripped.lower()).strip("_") or "section"
            current_lines = [stripped]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_name, "\n".join(current_lines).strip()))

    return [(name, body) for name, body in sections if body]


def load_resume_version_documents(version: ResumeVersion) -> list[Document]:
    """Convert an immutable ResumeVersion into section-aware LangChain Documents."""
    content = version.extracted_content or {}
    base_meta = {
        "user_id": str(version.user_id),
        "source_type": "resume",
        "source_id": str(version.id),
        "document_id": str(version.document_id),
        "version_id": str(version.id),
        "version_number": version.version_number,
        "version_type": version.version_type,
        "display_name": version.display_name,
    }

    if "raw_text" in content and content["raw_text"]:
        raw_text = str(content["raw_text"])
        sections = _split_resume_by_sections(raw_text)
        if len(sections) > 1:
            return [
                Document(
                    page_content=f"[{sec_name.upper()}]\n{sec_body}",
                    metadata={**base_meta, "section_type": sec_name},
                )
                for sec_name, sec_body in sections
            ]
        return [Document(page_content=raw_text, metadata={**base_meta, "section_type": "full"})]

    # Structured tailored draft format
    docs: list[Document] = []
    if content.get("summary"):
        docs.append(
            Document(
                page_content=f"[SUMMARY]\n{content['summary']}",
                metadata={**base_meta, "section_type": "summary"},
            )
        )
    if content.get("skill_categories") or content.get("skills"):
        cats = content.get("skill_categories") or {}
        if cats:
            skills_txt = "\n".join(f"{k}: {', '.join(v)}" for k, v in cats.items() if v)
        else:
            skills_txt = ", ".join(str(s) for s in content.get("skills", []))
        if skills_txt.strip():
            docs.append(
                Document(
                    page_content=f"[SKILLS]\n{skills_txt}",
                    metadata={**base_meta, "section_type": "skills"},
                )
            )
    if content.get("experience_bullets"):
        exp_txt = "\n".join(
            f"- {b.get('claim_text', b) if isinstance(b, dict) else b}"
            for b in content["experience_bullets"]
        )
        docs.append(
            Document(
                page_content=f"[EXPERIENCE]\n{exp_txt}",
                metadata={**base_meta, "section_type": "experience"},
            )
        )
    if content.get("project_bullets"):
        proj_txt = "\n".join(
            f"- {p.get('claim_text', p) if isinstance(p, dict) else p}"
            for p in content["project_bullets"]
        )
        docs.append(
            Document(
                page_content=f"[PROJECTS]\n{proj_txt}",
                metadata={**base_meta, "section_type": "projects"},
            )
        )
    if content.get("education_certifications"):
        edu_txt = "\n".join(f"- {e}" for e in content["education_certifications"])
        docs.append(
            Document(
                page_content=f"[EDUCATION]\n{edu_txt}",
                metadata={**base_meta, "section_type": "education"},
            )
        )

    if docs:
        return docs

    fallback = json.dumps(content, ensure_ascii=False, indent=2)
    if not fallback.strip() or fallback == "{}":
        return []
    return [Document(page_content=fallback, metadata={**base_meta, "section_type": "full"})]


def load_profile_fact_documents(
    profile: CareerProfile,
    facts: list[ProfileFact],
) -> list[Document]:
    """Convert CareerProfile summary and verified ProfileFacts into LangChain Documents."""
    docs: list[Document] = []
    if profile.summary.strip():
        docs.append(
            Document(
                page_content=f"Career Summary ({profile.display_name}): {profile.summary}",
                metadata={
                    "user_id": str(profile.user_id),
                    "source_type": "profile_fact",
                    "source_id": str(profile.id),
                    "document_id": str(profile.id),
                    "category": "summary",
                },
            )
        )

    for fact in facts:
        if fact.verification_status != "verified":
            continue
        val_str = json.dumps(fact.structured_value, ensure_ascii=False)
        text = f"[{fact.category.upper()}] {val_str}"
        if fact.evidence_reference:
            text += f" | Evidence: {fact.evidence_reference}"
        docs.append(
            Document(
                page_content=text,
                metadata={
                    "user_id": str(fact.user_id),
                    "source_type": "profile_fact",
                    "source_id": str(fact.id),
                    "document_id": str(profile.id),
                    "version_id": (
                        str(fact.source_resume_version_id)
                        if fact.source_resume_version_id
                        else None
                    ),
                    "category": fact.category,
                },
            )
        )
    return docs


def load_job_description_documents(
    jd: JobDescription,
    application: JobApplication,
) -> list[Document]:
    """Convert a JobDescription into LangChain Documents scoped to the owning user."""
    meta: dict[str, Any] = {
        "user_id": str(jd.user_id),
        "source_type": "job_description",
        "source_id": str(jd.id),
        "document_id": str(application.id),
        "company_name": application.company_name,
        "role_title": application.role_title,
    }
    return [Document(page_content=jd.original_text, metadata=meta)]
