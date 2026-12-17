"""Structured Pydantic schemas for LangChain/LangGraph agent outputs."""

from typing import Literal

from pydantic import BaseModel, Field


class JDAnalysisOutput(BaseModel):
    """Structured extraction from a job description."""

    company_name: str = Field(default="Unknown")
    role_title: str = Field(default="Unknown")
    location: str | None = None
    seniority: str | None = None
    responsibilities: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    tools_and_technologies: list[str] = Field(default_factory=list)
    domain_requirements: list[str] = Field(default_factory=list)
    soft_skills: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    ats_keywords: list[str] = Field(default_factory=list)
    education_requirements: list[str] = Field(default_factory=list)
    experience_requirements: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)


class ParsedResumeExperience(BaseModel):
    """Structured work experience entry extracted from an uploaded resume."""

    role: str = ""
    company: str = ""
    duration: str = ""
    bullets: list[str] = Field(default_factory=list)


class ParsedResumeProject(BaseModel):
    """Structured project entry extracted from an uploaded resume."""

    name: str = ""
    description: str = ""
    technologies: list[str] = Field(default_factory=list)
    outcomes: list[str] = Field(default_factory=list)


class ParsedResumeOutput(BaseModel):
    """Structured extraction of the candidate's original resume."""

    candidate_header: str = ""
    summary: str = ""
    technical_skills: list[str] = Field(default_factory=list)
    experience: list[ParsedResumeExperience] = Field(default_factory=list)
    projects: list[ParsedResumeProject] = Field(default_factory=list)
    education: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    measurable_results: list[str] = Field(default_factory=list)


class RequirementMatch(BaseModel):
    """Single JD requirement evaluated against candidate evidence."""

    requirement: str
    is_required: bool = True
    status: Literal["evidenced", "partially_evidenced", "not_evidenced", "unclear"]
    evidence_fact_ids: list[str] = Field(default_factory=list)
    evidence_snippets: list[str] = Field(default_factory=list)
    gap_type: Literal["none", "missing_from_resume", "genuine_gap"] = "none"
    recommendation: str = ""


class FitAnalysisOutput(BaseModel):
    """Evidence-backed candidate-to-job fit analysis."""

    matches: list[RequirementMatch] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    estimated_alignment_pct: int = Field(ge=0, le=100)
    methodology_note: str = (
        "Internal estimate based on verified profile and resume evidence; not a hiring prediction."
    )


class ClaimEvidenceLink(BaseModel):
    """Maps a tailored resume bullet/claim to verified candidate fact IDs."""

    claim_text: str
    evidence_fact_ids: list[str] = Field(default_factory=list)
    source_section: str = "experience"


class TailoredResumeDraft(BaseModel):
    """Truthful tailored resume draft awaiting user approval."""

    target_company: str = ""
    target_role: str = ""
    candidate_header: str = ""
    summary: str
    skills: list[str] = Field(default_factory=list)
    skill_categories: dict[str, list[str]] = Field(default_factory=dict)
    experience_bullets: list[ClaimEvidenceLink] = Field(default_factory=list)
    project_bullets: list[ClaimEvidenceLink] = Field(default_factory=list)
    education_certifications: list[str] = Field(default_factory=list)
    section_order: list[str] = Field(default_factory=list)
    removed_items: list[str] = Field(default_factory=list)
    before_after_summary: list[str] = Field(default_factory=list)
    change_log: list[str] = Field(default_factory=list)
    questions_for_user: list[str] = Field(default_factory=list)
