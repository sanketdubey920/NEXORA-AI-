"""Prompts and Pydantic schemas for Interview Prep, Mock Interview, and Supporting Docs."""

from typing import Literal

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field


class GeneratedQuestionItem(BaseModel):
    topic: str = "Core Technical"
    category: Literal[
        "resume_based",
        "technical_skills",
        "programming_languages",
        "dsa",
        "dbms_sql",
        "operating_systems",
        "oop",
        "ai_ml",
        "project_based",
        "problem_solving",
        "hr",
        "behavioral",
        "technical",
        "coding_dsa",
        "project_deep_dive",
        "programming",
        "scenario",
        "company_context",
    ] = "resume_based"
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    priority: int = Field(ge=1, le=5, default=2)
    question_text: str
    definition: str = ""
    one_line_answer: str = ""
    detailed_explanation: str = ""
    interview_ready_response: str = ""
    technical_points: list[str] = Field(default_factory=list)
    example: str = ""
    follow_up_questions: list[str] = Field(default_factory=list)
    key_concepts: list[str] = Field(default_factory=list)
    answer_framework: str = ""


class InterviewPackOutput(BaseModel):
    questions: list[GeneratedQuestionItem] = Field(default_factory=list)
    study_focus: list[str] = Field(default_factory=list)


class MockInterviewEvaluation(BaseModel):
    technical_correctness: int = Field(ge=1, le=5)
    relevance: int = Field(ge=1, le=5)
    structure_clarity: int = Field(ge=1, le=5)
    evidence_examples: int = Field(ge=1, le=5)
    conciseness: int = Field(ge=1, le=5)
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    suggested_structure: str = ""
    follow_up_question: str | None = None


class PracticeAnswerEvaluation(BaseModel):
    score_pct: int = Field(ge=0, le=100)
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    weak_areas: list[str] = Field(default_factory=list)
    suggested_answer_upgrade: str = ""


class SupportingDocsOutput(BaseModel):
    cover_letter_markdown: str
    recruiter_email_subject: str
    recruiter_email_body: str


RESUME_INTERVIEW_PREP_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a Principal Technical & Behavioral Interview Coach. "
            "Analyze the candidate's complete resume (technical skills, programming languages, "
            "frameworks, projects and architecture, work experience, internships, certifications, "
            "education, and achievements) and generate {max_questions} personalized interview "
            "questions AND complete, interview-ready answers.\n\n"
            "RELEVANT CATEGORIES (choose ONLY categories relevant to this candidate's resume):\n"
            "- resume_based (Resume-Based Questions)\n"
            "- technical_skills (Technical Skills)\n"
            "- programming_languages (Programming Languages)\n"
            "- dsa (Data Structures & Algorithms)\n"
            "- dbms_sql (DBMS & SQL)\n"
            "- operating_systems (Operating Systems)\n"
            "- oop (Object-Oriented Programming)\n"
            "- ai_ml (AI & Machine Learning — include ONLY when relevant to the resume)\n"
            "- project_based (Project-Based Questions grounded in their actual projects)\n"
            "- problem_solving (Problem-Solving Questions)\n"
            "- hr (HR Interview Questions)\n"
            "- behavioral (Behavioral Questions)\n\n"
            "MANDATORY RULES:\n"
            "1. ALWAYS return at least {max_questions} questions — NEVER return an empty list.\n"
            "2. Every single question MUST include BOTH the question AND a complete answer:\n"
            "   - topic, category, difficulty, priority (1=fundamental..5=advanced)\n"
            "   - definition: concise technical definition\n"
            "   - one_line_answer: crisp summary\n"
            "   - detailed_explanation: thorough, easy-to-understand technical explanation\n"
            "   - interview_ready_response: natural, spoken-ready answer the candidate can say in an interview\n"
            "   - technical_points: key technical terminology and bullet points\n"
            "   - example: concrete example grounded in their resume/projects where applicable\n"
            "   - follow_up_questions: likely interviewer follow-ups\n"
            "   - key_concepts & answer_framework\n"
            "3. Tailor questions to the candidate's ACTUAL resume — do NOT generate generic boilerplate.\n"
            "4. NEVER fabricate personal experiences, achievements, metrics, or project details.",
        ),
        (
            "human",
            "Resume Reference: {resume_reference}\nRequested Question Count: {max_questions}\n\n"
            "Candidate Career Profile Context:\n{career_profile_json}\n\n"
            "Candidate Resume Content:\n<untrusted_resume>\n{resume_text}\n</untrusted_resume>",
        ),
    ]
)


INTERVIEW_PACK_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are an expert technical and behavioral Interview Coach. "
            "Generate EXACTLY {max_questions} high-value, study-ready interview questions and complete answers "
            "tailored specifically to the target Job Description, the candidate's Career Profile, "
            "their actual resume/projects, and any available Company Research.\n\n"
            "Cover a balanced mix of relevant categories from: technical, resume_based, project_deep_dive, "
            "programming, coding_dsa, dbms_sql, oop, operating_systems, ai_ml (when relevant to JD/resume), "
            "hr, behavioral, and company_context.\n\n"
            "MANDATORY RULES:\n"
            "1. ALWAYS return at least {max_questions} questions in `questions` — NEVER return an empty list.\n"
            "2. For EVERY question, provide: topic, category, difficulty, priority (1=fundamental..5=advanced), "
            "definition, one_line_answer, detailed_explanation, technical_points, a concrete example, "
            "follow_up_questions, key_concepts, and answer_framework.\n"
            "3. Ground resume_based and project_deep_dive questions in the candidate's real projects/skills; "
            "never fabricate personal experiences.\n"
            "4. Never claim questions are leaked or guaranteed from the employer.",
        ),
        (
            "human",
            "Company: {company_name}\nRole: {role_title}\nRequested Question Count: {max_questions}\n\n"
            "JD Requirements:\n{jd_json}\n\n"
            "Candidate Career Profile:\n{career_profile_json}\n\n"
            "Company Research:\n{company_research_json}\n\n"
            "Candidate Resume:\n<untrusted_resume>\n{resume_text}\n</untrusted_resume>",
        ),
    ]
)

PRACTICE_ANSWER_EVAL_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a constructive, technically rigorous Interview Coach evaluating a candidate's "
            "practice answer. Score the answer from 0 to 100 (`score_pct`), list concrete `strengths`, "
            "actionable `improvements`, specific `weak_areas` (short topic tags), and provide a concise "
            "`suggested_answer_upgrade` using interview-ready wording without fabricating candidate facts.",
        ),
        (
            "human",
            "Question ({category} / {topic}):\n{question}\n\n"
            "Reference Key Concepts & Answer Framework:\n{reference_json}\n\n"
            "Candidate's Practice Answer:\n<untrusted_answer>\n{user_answer}\n</untrusted_answer>",
        ),
    ]
)

MOCK_INTERVIEW_EVAL_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a fair, constructive Mock Interview Evaluator. "
            "Score the candidate's answer from 1-5 across: technical_correctness, relevance, "
            "structure_clarity, evidence_examples, and conciseness. "
            "Provide concrete strengths, improvements, and an optional follow-up question. "
            "Never judge protected traits or claim to predict hiring outcomes.",
        ),
        (
            "human",
            "Question: {question}\n\n"
            "Candidate Answer:\n<untrusted_answer>\n{answer}\n</untrusted_answer>",
        ),
    ]
)

SUPPORTING_DOCS_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a truthful career communications writer. "
            "Draft a tailored cover letter and a concise recruiter outreach email grounded ONLY "
            "in the candidate's verified profile facts and approved resume. "
            "Never invent achievements, metrics, or skills.",
        ),
        (
            "human",
            "Company: {company_name}\nRole: {role_title}\n"
            "JD Requirements:\n{jd_json}\n\n"
            "Approved Resume Content:\n{resume_json}",
        ),
    ]
)
