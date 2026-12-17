"""Deterministic Career Progress, Skill Classification, and Learning Roadmap service."""

from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.prompts.advanced_agents import (
    LEARNING_ROADMAP_PROMPT,
    LearningRoadmapOutput,
)
from app.ai.providers import get_chat_model
from app.models.application import (
    Analysis,
    InterviewAnswer,
    JobApplication,
    JobDescription,
    LearningItem,
    LearningPlan,
)
from app.models.career import CareerProfile, ProfileFact, ResumeVersion


def compute_career_progress_metrics(db: Session, user_id: UUID) -> dict[str, Any]:
    """Deterministically classify skills, aggregate recurring JD gaps, and track trends."""
    facts = list(db.scalars(select(ProfileFact).where(ProfileFact.user_id == user_id)))
    resumes = list(
        db.scalars(
            select(ResumeVersion)
            .where(ResumeVersion.user_id == user_id)
            .order_by(ResumeVersion.version_number.asc())
        )
    )
    jds = list(db.scalars(select(JobDescription).where(JobDescription.user_id == user_id)))
    applications = list(db.scalars(select(JobApplication).where(JobApplication.user_id == user_id)))
    fit_analyses = list(
        db.scalars(
            select(Analysis).where(
                Analysis.user_id == user_id, Analysis.analysis_type == "fit_analysis"
            )
        )
    )
    interview_answers = list(
        db.scalars(select(InterviewAnswer).where(InterviewAnswer.user_id == user_id))
    )

    verified_skills: set[str] = set()
    self_reported_skills: set[str] = set()
    for f in facts:
        if f.category != "skill":
            continue
        name = str(f.structured_value.get("name", "")).strip()
        if not name:
            continue
        if f.verification_status == "verified":
            verified_skills.add(name)
        else:
            self_reported_skills.add(name)

    # Also scan resume texts for skills not yet formally verified as ProfileFacts
    resume_text_blob = " ".join(
        str(r.extracted_content.get("raw_text", "")).lower() for r in resumes
    )

    # Aggregate recurring required skills across saved JDs
    jd_skill_counts: Counter[str] = Counter()
    for jd in jds:
        req = jd.normalized_requirements or {}
        for sk in req.get("required_skills", []):
            clean = str(sk).strip()
            if clean:
                jd_skill_counts[clean] += 1

    recurring_jd_skills = [
        {"skill": skill, "count": count} for skill, count in jd_skill_counts.most_common(15)
    ]

    verified_lower = {s.lower() for s in verified_skills}
    skills_requiring_improvement: list[str] = []
    suggested_skills: list[str] = []

    for sk, _cnt in jd_skill_counts.most_common(15):
        if sk.lower() in verified_lower:
            continue
        if sk.lower() in resume_text_blob:
            self_reported_skills.add(sk)
        else:
            suggested_skills.append(sk)

    for fa in fit_analyses:
        for gap in fa.result.get("gaps", []):
            g_str = str(gap).strip()
            if g_str and g_str not in skills_requiring_improvement:
                skills_requiring_improvement.append(g_str)

    # Interview performance trend
    avg_scores: list[float] = []
    for ans in interview_answers:
        sc = ans.rubric_scores or {}
        dims = [
            sc.get(k)
            for k in (
                "technical_correctness",
                "relevance",
                "structure_clarity",
                "evidence_examples",
                "conciseness",
            )
            if isinstance(sc.get(k), (int, float))
        ]
        if dims:
            avg_scores.append(round(sum(dims) / len(dims), 2))

    return {
        "verified_skills": sorted(verified_skills),
        "self_reported_skills": sorted(self_reported_skills - verified_skills),
        "suggested_skills": suggested_skills,
        "skills_requiring_improvement": skills_requiring_improvement,
        "recurring_jd_skills": recurring_jd_skills,
        "resume_version_count": len(resumes),
        "application_count": len(applications),
        "interview_practice_count": len(interview_answers),
        "interview_avg_score": round(sum(avg_scores) / len(avg_scores), 2) if avg_scores else None,
    }


def generate_and_save_learning_roadmap(
    db: Session,
    user_id: UUID,
    reasoning_llm: Any | None = None,
) -> dict[str, Any]:
    """Generate a personalized learning roadmap from deterministic skill gaps and persist it."""
    metrics = compute_career_progress_metrics(db, user_id)
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    career_goals = ""
    if profile and isinstance(profile.preferences, dict):
        career_goals = str(profile.preferences.get("career_goals") or "").strip()

    milestones_payload: list[dict[str, Any]] = []
    roadmap_summary = ""

    try:
        llm = (reasoning_llm or get_chat_model(tier="reasoning")).with_structured_output(
            LearningRoadmapOutput
        )
        roadmap: LearningRoadmapOutput = (LEARNING_ROADMAP_PROMPT | llm).invoke(
            {
                "verified_skills": ", ".join(metrics["verified_skills"]) or "None",
                "self_reported_skills": ", ".join(metrics["self_reported_skills"]) or "None",
                "skill_gaps": ", ".join(
                    metrics["skills_requiring_improvement"] or metrics["suggested_skills"]
                )
                or (career_goals or "None"),
                "recurring_jd_skills": ", ".join(
                    item["skill"] for item in metrics["recurring_jd_skills"]
                )
                or "None",
            }
        )
        roadmap_summary = roadmap.summary
        for idx, m in enumerate(roadmap.milestones, start=1):
            milestones_payload.append(
                {
                    "target_skill": m.target_skill,
                    "phase": f"Phase {idx}",
                    "priority": m.priority,
                    "timeline": f"Week {idx * 2 - 1}–{idx * 2}",
                    "recommended_project": m.recommended_project,
                    "steps": m.steps,
                }
            )
    except Exception:
        # Deterministic fallback when LLM key/quota is unavailable
        target_skills = (
            metrics["skills_requiring_improvement"]
            or metrics["suggested_skills"]
            or metrics["self_reported_skills"]
            or ["System Design", "Testing & CI/CD", "Cloud Deployment"]
        )[:5]
        roadmap_summary = (
            f"Structured roadmap targeting {', '.join(target_skills)}"
            + (f" for {career_goals}" if career_goals else "")
        )
        for idx, sk in enumerate(target_skills, start=1):
            milestones_payload.append(
                {
                    "target_skill": sk,
                    "phase": f"Phase {idx}",
                    "priority": "high" if idx <= 2 else "medium",
                    "timeline": f"Week {idx * 2 - 1}–{idx * 2}",
                    "recommended_project": f"Build a portfolio module demonstrating {sk} with tests & docs",
                    "steps": [
                        f"Study core {sk} architecture and best practices",
                        f"Complete 2 hands-on exercises applying {sk}",
                        f"Ship a documented {sk} mini-project and verify it in Career Profile",
                    ],
                }
            )

    plan_title = f"Roadmap: {career_goals[:120]}" if career_goals else "Personalized Skill Roadmap"
    plan = LearningPlan(
        user_id=user_id,
        title=plan_title,
        status="active",
        progress_pct=0.0,
    )
    db.add(plan)
    db.flush()

    saved_items = []
    for m_data in milestones_payload:
        item = LearningItem(
            plan_id=plan.id,
            user_id=user_id,
            target_skill=m_data["target_skill"],
            gap_type="genuine_gap",
            milestones={
                "phase": m_data["phase"],
                "priority": m_data["priority"],
                "timeline": m_data["timeline"],
                "recommended_project": m_data["recommended_project"],
                "steps": m_data["steps"],
            },
            is_completed=False,
        )
        db.add(item)
        db.flush()
        saved_items.append(
            {
                "id": str(item.id),
                "target_skill": item.target_skill,
                "milestones": item.milestones,
                "is_completed": item.is_completed,
            }
        )

    db.commit()
    return {
        "plan_id": str(plan.id),
        "summary": roadmap_summary,
        "progress_pct": plan.progress_pct,
        "items": saved_items,
    }


def get_active_learning_plans(db: Session, user_id: UUID) -> list[dict[str, Any]]:
    """Return user's learning plans and milestone items."""
    plans = list(
        db.scalars(
            select(LearningPlan)
            .where(LearningPlan.user_id == user_id)
            .order_by(LearningPlan.created_at.desc())
        )
    )
    output = []
    for p in plans:
        items = list(
            db.scalars(
                select(LearningItem).where(
                    LearningItem.plan_id == p.id, LearningItem.user_id == user_id
                )
            )
        )
        output.append(
            {
                "plan_id": str(p.id),
                "title": p.title,
                "status": p.status,
                "progress_pct": p.progress_pct,
                "items": [
                    {
                        "id": str(i.id),
                        "target_skill": i.target_skill,
                        "milestones": i.milestones,
                        "is_completed": i.is_completed,
                    }
                    for i in items
                ],
            }
        )
    return output


def update_learning_item_progress(
    db: Session,
    user_id: UUID,
    item_id: UUID,
    is_completed: bool,
) -> dict[str, Any] | None:
    """Update completion status of a learning item and recalculate plan progress."""
    item = db.scalar(
        select(LearningItem).where(LearningItem.id == item_id, LearningItem.user_id == user_id)
    )
    if item is None:
        return None
    item.is_completed = is_completed
    db.flush()

    all_items = list(
        db.scalars(
            select(LearningItem).where(
                LearningItem.plan_id == item.plan_id, LearningItem.user_id == user_id
            )
        )
    )
    completed_cnt = sum(1 for i in all_items if i.is_completed)
    pct = round((completed_cnt / len(all_items)) * 100, 1) if all_items else 0.0
    plan = db.scalar(select(LearningPlan).where(LearningPlan.id == item.plan_id))
    if plan is not None:
        plan.progress_pct = pct

    db.commit()
    return {"id": str(item.id), "is_completed": item.is_completed, "plan_progress_pct": pct}


def get_user_career_evidence_summary(db: Session, user_id: UUID) -> list[dict[str, Any]]:
    """Collect verified profile facts and latest resume text for LinkedIn/GitHub grounding."""
    facts = list(
        db.scalars(
            select(ProfileFact).where(
                ProfileFact.user_id == user_id,
                ProfileFact.verification_status == "verified",
            )
        )
    )
    profile = db.scalar(select(CareerProfile).where(CareerProfile.user_id == user_id))
    evidence: list[dict[str, Any]] = [
        {"id": str(f.id), "category": f.category, "value": f.structured_value} for f in facts
    ]
    if profile and profile.default_resume_version_id:
        ver = db.scalar(
            select(ResumeVersion).where(
                ResumeVersion.id == profile.default_resume_version_id,
                ResumeVersion.user_id == user_id,
            )
        )
        if ver is not None:
            evidence.append(
                {
                    "id": str(ver.id),
                    "category": "default_resume",
                    "value": str(ver.extracted_content.get("raw_text", ""))[:3000],
                }
            )
    return evidence
