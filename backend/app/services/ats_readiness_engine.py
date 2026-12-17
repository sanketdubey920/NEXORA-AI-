"""Deterministic ATS-Readiness Checker (transparent rubric, never claims real ATS score)."""

import re
from dataclasses import dataclass, field
from typing import Any

STANDARD_HEADINGS = ("experience", "education", "skills", "projects")


def _keyword_in_text(keyword: str, text_lower: str) -> bool:
    """Match a skill/keyword with token boundaries so 'go' doesn't match 'mongo'."""
    kw = keyword.strip().lower()
    if not kw:
        return False
    pattern = rf"(?<![a-z0-9_]){re.escape(kw)}(?![a-z0-9_])"
    if re.search(pattern, text_lower):
        return True
    # Fallback for punctuation-heavy tokens like C++ / C# / .NET
    return kw in text_lower and any(ch in kw for ch in ("+", "#", "."))


@dataclass(frozen=True)
class ATSCheckItem:
    """Single deterministic ATS-readiness check result."""

    check_name: str
    status: str  # pass | warn | fail
    detail: str
    recommendation: str = ""


@dataclass(frozen=True)
class ATSReadinessReport:
    """Transparent ATS-readiness report and estimated compatibility indicator."""

    checks: list[ATSCheckItem] = field(default_factory=list)
    keyword_coverage_pct: int = 0
    matched_keywords: list[str] = field(default_factory=list)
    missing_keywords: list[str] = field(default_factory=list)
    disclaimer: str = (
        "Estimated compatibility indicator based on transparent formatting and keyword rules; "
        "not an employer ATS score."
    )


def evaluate_ats_readiness(
    resume_text: str,
    required_skills: list[str],
    parser_warnings: list[str] | None = None,
    preferred_skills: list[str] | None = None,
    ats_keywords: list[str] | None = None,
) -> ATSReadinessReport:
    """Run deterministic parseability, structure, contact, and keyword checks."""
    checks: list[ATSCheckItem] = []
    lower_text = resume_text.lower()

    # 1. Selectable text check
    if len(resume_text.strip()) < 100:
        checks.append(
            ATSCheckItem(
                check_name="Selectable Text",
                status="fail",
                detail="Very little selectable text extracted.",
                recommendation=(
                    "Export resume as text-based PDF or DOCX rather than a scanned image."
                ),
            )
        )
    else:
        checks.append(
            ATSCheckItem(
                check_name="Selectable Text",
                status="pass",
                detail="Resume text is cleanly selectable.",
            )
        )

    # 2. Contact details check (email)
    has_email = bool(re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", resume_text))
    checks.append(
        ATSCheckItem(
            check_name="Contact Email",
            status="pass" if has_email else "warn",
            detail="Email address detected." if has_email else "No email address detected.",
            recommendation="" if has_email else "Include a plain-text email address in the header.",
        )
    )

    # 3. Standard headings
    found_headings = [h for h in STANDARD_HEADINGS if h in lower_text]
    checks.append(
        ATSCheckItem(
            check_name="Standard Section Headings",
            status="pass" if len(found_headings) >= 2 else "warn",
            detail=f"Detected headings: {', '.join(found_headings) or 'none'}.",
            recommendation=(
                ""
                if len(found_headings) >= 2
                else "Use standard headings like Experience, Education, Skills, and Projects."
            ),
        )
    )

    # 4. Parser layout warnings (tables, images)
    for warning in parser_warnings or []:
        checks.append(
            ATSCheckItem(
                check_name="Layout Complexity",
                status="warn",
                detail=warning,
                recommendation="Prefer a clean single-column layout without tables or images.",
            )
        )

    # 5. Keyword coverage (deduplicated, required skills + optional preferred/ATS keywords)
    seen_kw: set[str] = set()
    target_keywords: list[str] = []
    for kw in [*(required_skills or []), *(preferred_skills or []), *(ats_keywords or [])]:
        clean = kw.strip()
        if clean and clean.lower() not in seen_kw:
            seen_kw.add(clean.lower())
            target_keywords.append(clean)

    matched: list[str] = []
    missing: list[str] = []
    for skill in target_keywords:
        if _keyword_in_text(skill, lower_text):
            matched.append(skill)
        else:
            missing.append(skill)

    total = len(matched) + len(missing)
    coverage_pct = round((len(matched) / total) * 100) if total > 0 else 100

    return ATSReadinessReport(
        checks=checks,
        keyword_coverage_pct=coverage_pct,
        matched_keywords=matched,
        missing_keywords=missing,
    )


def compute_skill_match(
    parsed_resume: dict[str, Any],
    jd_analysis: dict[str, Any],
    resume_text: str,
) -> dict[str, Any]:
    """Deterministically compare parsed resume skills & text against JD requirements."""
    skill_tokens = [str(s) for s in parsed_resume.get("technical_skills", []) if str(s).strip()]
    corpus_lower = (resume_text + "\n" + ", ".join(skill_tokens)).lower()

    req_skills = [str(s).strip() for s in jd_analysis.get("required_skills", []) if str(s).strip()]
    pref_skills = [
        str(s).strip() for s in jd_analysis.get("preferred_skills", []) if str(s).strip()
    ]
    ats_kw = [str(s).strip() for s in jd_analysis.get("ats_keywords", []) if str(s).strip()]

    matching_skills: list[str] = []
    missing_required: list[str] = []
    for sk in req_skills:
        if _keyword_in_text(sk, corpus_lower):
            matching_skills.append(sk)
        else:
            missing_required.append(sk)

    missing_preferred: list[str] = []
    for sk in pref_skills:
        if _keyword_in_text(sk, corpus_lower):
            if sk not in matching_skills:
                matching_skills.append(sk)
        else:
            missing_preferred.append(sk)

    matched_ats: list[str] = []
    missing_ats: list[str] = []
    for kw in ats_kw:
        if _keyword_in_text(kw, corpus_lower):
            matched_ats.append(kw)
        else:
            missing_ats.append(kw)

    # Score projects by overlap with JD skills/responsibilities
    jd_terms = {t.lower() for t in [*req_skills, *pref_skills, *ats_kw]}
    ranked_projects: list[tuple[int, str]] = []
    for proj in parsed_resume.get("projects", []):
        if isinstance(proj, dict):
            name = str(proj.get("name", "")).strip()
            blob = " ".join(
                [
                    name,
                    str(proj.get("description", "")),
                    " ".join(str(t) for t in proj.get("technologies", [])),
                ]
            ).lower()
            score = sum(1 for term in jd_terms if _keyword_in_text(term, blob))
            if name:
                ranked_projects.append((score, name))
    ranked_projects.sort(key=lambda x: x[0], reverse=True)

    total_req = len(req_skills)
    orig_score = (
        round((len([s for s in req_skills if s in matching_skills]) / total_req) * 100)
        if total_req
        else 0
    )

    return {
        "matching_skills": matching_skills,
        "missing_required_skills": missing_required,
        "missing_preferred_skills": missing_preferred,
        "matched_ats_keywords": matched_ats,
        "missing_ats_keywords": missing_ats,
        "relevant_projects": [name for _, name in ranked_projects],
        "original_match_score_pct": orig_score,
    }


def sanitize_and_prioritize_skills(
    draft_dict: dict[str, Any],
    allowed_corpus: str,
    jd_analysis: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Strip any skill not grounded in allowed_corpus and prioritize JD-relevant skills."""
    corpus_lower = allowed_corpus.lower()
    jd_terms = {
        str(s).strip().lower()
        for s in [
            *jd_analysis.get("required_skills", []),
            *jd_analysis.get("preferred_skills", []),
            *jd_analysis.get("ats_keywords", []),
        ]
        if str(s).strip()
    }

    removed_fabricated: list[str] = []
    raw_skills = [str(s).strip() for s in draft_dict.get("skills", []) if str(s).strip()]
    verified_skills: list[str] = []
    seen: set[str] = set()
    for sk in raw_skills:
        if _keyword_in_text(sk, corpus_lower):
            if sk.lower() not in seen:
                seen.add(sk.lower())
                verified_skills.append(sk)
        else:
            removed_fabricated.append(sk)

    # Prioritize JD-relevant skills first
    verified_skills.sort(key=lambda s: 0 if s.lower() in jd_terms else 1)
    draft_dict["skills"] = verified_skills

    raw_cats = draft_dict.get("skill_categories") or {}
    clean_cats: dict[str, list[str]] = {}
    for cat, items in raw_cats.items():
        if not isinstance(items, list):
            continue
        kept: list[str] = []
        for item in items:
            s_item = str(item).strip()
            if not s_item:
                continue
            if _keyword_in_text(s_item, corpus_lower):
                kept.append(s_item)
            elif s_item not in removed_fabricated:
                removed_fabricated.append(s_item)
        if kept:
            kept.sort(key=lambda s: 0 if s.lower() in jd_terms else 1)
            clean_cats[str(cat)] = kept
    draft_dict["skill_categories"] = clean_cats
    return draft_dict, removed_fabricated


def evaluate_resume_quality(
    original_text: str,
    draft_dict: dict[str, Any],
    jd_analysis: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically verify the tailored draft actually modified & improved the resume."""
    issues: list[str] = []
    summary = str(draft_dict.get("summary", "")).strip()
    exp_bullets = [
        str(b.get("claim_text", b)) if isinstance(b, dict) else str(b)
        for b in draft_dict.get("experience_bullets", [])
    ]
    proj_bullets = [
        str(p.get("claim_text", p)) if isinstance(p, dict) else str(p)
        for p in draft_dict.get("project_bullets", [])
    ]

    if len(summary) < 30:
        issues.append("Professional summary is too short or missing.")

    if not exp_bullets and not proj_bullets:
        issues.append("Tailored resume has no experience or project bullets.")

    # Check if tailored text is meaningfully different from original
    tailored_blob = " ".join([summary, *exp_bullets, *proj_bullets]).strip()
    orig_words = set(re.findall(r"[a-zA-Z0-9]+", original_text.lower()))
    tailored_words = set(re.findall(r"[a-zA-Z0-9]+", tailored_blob.lower()))
    has_modifications = tailored_blob.lower() != original_text.strip().lower()
    if orig_words and tailored_words:
        jaccard = len(orig_words & tailored_words) / len(orig_words | tailored_words)
        similarity_pct = round(jaccard * 100)
    else:
        similarity_pct = 0

    # Check duplicate bullets
    all_bullets = [b.strip().lower() for b in [*exp_bullets, *proj_bullets] if b.strip()]
    if len(all_bullets) != len(set(all_bullets)):
        issues.append("Duplicate bullets detected across sections.")

    # Check role reflection
    role_title = str(jd_analysis.get("role_title", "")).strip().lower()
    req_skills = [str(s).strip().lower() for s in jd_analysis.get("required_skills", [])]
    tailored_lower = (
        tailored_blob.lower() + " " + " ".join(str(s).lower() for s in draft_dict.get("skills", []))
    )
    role_tokens = [
        t for t in re.findall(r"[a-z]{3,}", role_title) if t not in {"and", "the", "for"}
    ]
    reflects_role = any(t in tailored_lower for t in role_tokens) or any(
        _keyword_in_text(sk, tailored_lower) for sk in req_skills
    )
    if not reflects_role and (role_tokens or req_skills):
        issues.append("Tailored resume does not sufficiently reflect target role or skills.")

    return {
        "is_acceptable": len(issues) == 0,
        "has_modifications": has_modifications,
        "reflects_target_role": reflects_role,
        "issues": issues,
        "similarity_to_original_pct": similarity_pct,
    }
