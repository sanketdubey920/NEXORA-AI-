"""Deterministic + optional LLM-enriched Career Profile extraction and conflict detection."""

import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.career import CareerProfile, ProfileFact, ResumeVersion

KNOWN_LANGUAGES = {
    "python", "javascript", "typescript", "java", "c++", "c#", "go", "golang",
    "rust", "sql", "r", "scala", "kotlin", "swift", "php", "ruby", "bash",
}
KNOWN_FRAMEWORKS = {
    "react", "next.js", "nextjs", "fastapi", "django", "flask", "spring",
    "node.js", "nodejs", "express", "pytorch", "tensorflow", "langchain",
    "langgraph", "scikit-learn", "pandas", "numpy", "tailwind", "angular", "vue",
}
KNOWN_TOOLS = {
    "docker", "kubernetes", "git", "github", "aws", "gcp", "azure",
    "postgresql", "postgres", "pgvector", "redis", "mongodb", "mysql",
    "linux", "terraform", "jenkins", "ci/cd", "playwright", "pytest",
}

_BULLET_PREFIX_RE = re.compile(r"^[\s•●○▪▫◦‣⁃\-*–—]+")
_ONLY_PUNCT_RE = re.compile(r"^[\W_]+$")


def _clean_line(raw: str) -> str:
    """Strip bullet markers, excess whitespace, and trailing stray punctuation."""
    cleaned = _BULLET_PREFIX_RE.sub("", raw).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned


def _merge_wrapped_lines(raw_lines: list[str]) -> list[str]:
    """Rejoin PDF/DOCX lines that wrapped mid-sentence while preserving real bullets/headers."""
    merged: list[str] = []
    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped or _ONLY_PUNCT_RE.match(stripped):
            continue
        starts_with_bullet = bool(_BULLET_PREFIX_RE.match(stripped)) and stripped[0] in "•●○▪▫◦‣⁃-*–—"
        cleaned = _clean_line(stripped)
        if not cleaned or len(cleaned) < 3 or _ONLY_PUNCT_RE.match(cleaned):
            continue

        # Continuation heuristic: previous line did not end with sentence punctuation and
        # current line is not a bullet, not a short header, and starts lowercase or with comma/paren.
        if (
            merged
            and not starts_with_bullet
            and len(merged[-1]) < 240
            and not merged[-1].endswith((".", "!", "?", ":"))
            and (cleaned[0].islower() or cleaned[0] in (",", ")", ";"))
        ):
            merged[-1] = f"{merged[-1]} {cleaned}"
        else:
            merged.append(cleaned)
    return merged


def _dedupe_items(items: list[str], limit: int) -> list[str]:
    """Deduplicate extracted entries case-insensitively and drop short/incomplete noise."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        norm = re.sub(r"[^a-z0-9]+", " ", item.lower()).strip()
        if len(norm) < 4 or norm in seen:
            continue
        seen.add(norm)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def extract_structured_profile_from_text(raw_text: str) -> dict[str, Any]:
    """Deterministically extract clean contact, skills, education, experience, and projects."""
    text = raw_text or ""
    lower = text.lower()
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text)
    phone_match = re.search(r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3}\)?[\s-]?)\d{3}[\s-]?\d{4}", text)
    linkedin_match = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_-]+", text, re.I)
    github_match = re.search(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_-]+", text, re.I)

    def _find_tokens(vocab: set[str]) -> list[str]:
        found: list[str] = []
        for tok in sorted(vocab):
            pattern = rf"(?<![a-z0-9_]){re.escape(tok)}(?![a-z0-9_])"
            if re.search(pattern, lower) or (any(c in tok for c in "+#.") and tok in lower):
                found.append(tok)
        return found

    languages = _find_tokens(KNOWN_LANGUAGES)
    frameworks = _find_tokens(KNOWN_FRAMEWORKS)
    tools = _find_tokens(KNOWN_TOOLS)

    # Section-based extraction with wrapped-line merging
    raw_sections: dict[str, list[str]] = {
        "summary": [],
        "education": [],
        "experience": [],
        "projects": [],
        "certifications": [],
        "achievements": [],
    }
    current_sec: str | None = None
    for ln in raw_lines:
        low_ln = _clean_line(ln).lower().rstrip(":")
        if len(low_ln) <= 40 and not _ONLY_PUNCT_RE.match(low_ln):
            if any(k in low_ln for k in ("summary", "objective", "profile", "about")):
                current_sec = "summary"
                continue
            if "education" in low_ln or "academic" in low_ln:
                current_sec = "education"
                continue
            if any(k in low_ln for k in ("experience", "employment", "work history", "internship")):
                current_sec = "experience"
                continue
            if "project" in low_ln:
                current_sec = "projects"
                continue
            if "certification" in low_ln or "license" in low_ln:
                current_sec = "certifications"
                continue
            if any(k in low_ln for k in ("achievement", "award", "honor")):
                current_sec = "achievements"
                continue
            if "skill" in low_ln or "technologies" in low_ln:
                current_sec = None
                continue
        if current_sec is not None:
            raw_sections[current_sec].append(ln)

    summary_lines = _merge_wrapped_lines(raw_sections["summary"])
    education = _dedupe_items(_merge_wrapped_lines(raw_sections["education"]), 8)
    experience = _dedupe_items(_merge_wrapped_lines(raw_sections["experience"]), 15)
    projects = _dedupe_items(_merge_wrapped_lines(raw_sections["projects"]), 12)
    certifications = _dedupe_items(_merge_wrapped_lines(raw_sections["certifications"]), 8)
    achievements = _dedupe_items(_merge_wrapped_lines(raw_sections["achievements"]), 8)

    first_name = _clean_line(raw_lines[0])[:120] if raw_lines and "@" not in raw_lines[0] else ""
    return {
        "display_name": first_name,
        "contact_info": {
            "email": email_match.group(0) if email_match else "",
            "phone": phone_match.group(0) if phone_match else "",
            "linkedin": linkedin_match.group(0) if linkedin_match else "",
            "github": github_match.group(0) if github_match else "",
        },
        "summary": " ".join(summary_lines)[:1000],
        "languages": languages,
        "frameworks": frameworks,
        "tools": tools,
        "education": education,
        "experience": experience,
        "projects": projects,
        "certifications": certifications,
        "achievements": achievements,
    }


def sync_resume_to_career_profile(
    db: Session,
    user_id: UUID,
    version: ResumeVersion,
    raw_text: str,
) -> list[dict[str, Any]]:
    """Extract facts from a Master Resume into the single common CareerProfile and detect conflicts."""
    extracted = extract_structured_profile_from_text(raw_text)
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    if profile is None:
        profile = CareerProfile(
            user_id=user_id,
            profile_name="Primary",
            display_name=extracted["display_name"] or "Candidate",
        )
        db.add(profile)
        db.flush()

    contact = dict(profile.contact_info or {})
    for k, v in extracted["contact_info"].items():
        if v and not contact.get(k):
            contact[k] = v
    profile.contact_info = contact
    if not profile.summary and extracted["summary"]:
        profile.summary = extracted["summary"]

    existing_facts = list(
        db.scalars(
            select(ProfileFact).where(
                ProfileFact.profile_id == profile.id,
                ProfileFact.user_id == user_id,
            )
        )
    )
    existing_keys = {
        (
            f.category,
            re.sub(
                r"[^a-z0-9]+",
                " ",
                str(
                    f.structured_value.get("name")
                    or f.structured_value.get("title")
                    or f.structured_value.get("text")
                    or ""
                ).lower(),
            ).strip(),
        )
        for f in existing_facts
    }

    conflicts: list[dict[str, Any]] = []
    prefs = dict(profile.preferences or {})
    existing_conflicts = list(prefs.get("pending_conflicts") or [])

    def _add_fact(category: str, val: dict[str, Any], evidence: str) -> None:
        raw_val = str(val.get("name") or val.get("title") or val.get("text") or "").strip()
        norm_key = re.sub(r"[^a-z0-9]+", " ", raw_val.lower()).strip()
        if len(norm_key) < 2 or (category, norm_key) in existing_keys:
            return
        existing_keys.add((category, norm_key))
        db.add(
            ProfileFact(
                profile_id=profile.id,
                user_id=user_id,
                category=category,
                structured_value=val,
                source_type="resume_extracted",
                source_resume_version_id=version.id,
                evidence_reference=evidence[:500],
                verification_status="extracted",
            )
        )

    for lang in extracted["languages"]:
        _add_fact(
            "skill",
            {"name": lang, "group": "programming_language"},
            f"Extracted from {version.display_name}",
        )
    for fw in extracted["frameworks"]:
        _add_fact(
            "skill",
            {"name": fw, "group": "framework"},
            f"Extracted from {version.display_name}",
        )
    for tool in extracted["tools"]:
        _add_fact(
            "skill",
            {"name": tool, "group": "tool"},
            f"Extracted from {version.display_name}",
        )

    for edu in extracted["education"]:
        edu_years = set(re.findall(r"\b(?:19|20)\d{2}\b", edu))
        for ef in existing_facts:
            if ef.category == "education" and ef.source_resume_version_id != version.id:
                prev_text = str(ef.structured_value.get("text") or "")
                prev_years = set(re.findall(r"\b(?:19|20)\d{2}\b", prev_text))
                if edu_years and prev_years and edu_years != prev_years and any(
                    w in prev_text.lower() for w in edu.lower().split()[:3] if len(w) > 3
                ):
                    conflicts.append(
                        {
                            "id": str(uuid4()),
                            "category": "education",
                            "existing_fact_id": str(ef.id),
                            "existing_value": prev_text,
                            "incoming_value": edu,
                            "source_resume_id": str(version.id),
                            "source_resume_name": version.display_name,
                            "status": "pending",
                        }
                    )
        _add_fact("education", {"text": edu}, f"Extracted from {version.display_name}")

    for exp in extracted["experience"]:
        _add_fact("experience", {"text": exp}, f"Extracted from {version.display_name}")
    for proj in extracted["projects"]:
        _add_fact("project", {"text": proj}, f"Extracted from {version.display_name}")
    for cert in extracted["certifications"]:
        _add_fact("certification", {"text": cert}, f"Extracted from {version.display_name}")
    for ach in extracted["achievements"]:
        _add_fact("achievement", {"text": ach}, f"Extracted from {version.display_name}")

    if conflicts:
        prefs["pending_conflicts"] = (existing_conflicts + conflicts)[-20:]
        profile.preferences = prefs

    db.commit()
    return conflicts
