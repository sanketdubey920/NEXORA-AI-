"""Cyclic LangGraph Mock Interview workflow with rubric evaluation and HITL turns."""

from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.ai.prompts.interview_and_docs import (
    MOCK_INTERVIEW_EVAL_PROMPT,
    MockInterviewEvaluation,
)
from app.ai.providers import get_chat_model


class MockInterviewState(TypedDict, total=False):
    """Typed state for cyclic adaptive text/voice mock interviews."""

    session_id: str
    questions: list[str]
    current_index: int
    latest_answer: str
    evaluations: list[dict[str, Any]]
    completed: bool
    adaptive: bool
    round_type: str
    max_questions: int
    resume_context: str
    jd_context: str


def build_mock_interview_graph(
    reasoning_llm: Any | None = None,
    checkpointer: Any | None = None,
):
    """Build cyclic LangGraph mock interview workflow."""

    def _get_llm():
        return reasoning_llm or get_chat_model(tier="reasoning")

    def ask_question_node(state: MockInterviewState) -> dict[str, Any]:
        idx = state.get("current_index", 0)
        questions = state.get("questions", [])
        if idx >= len(questions):
            return {"completed": True}

        answer_payload = interrupt(
            {
                "question_index": idx,
                "question": questions[idx],
            }
        )
        answer_text = (
            answer_payload.get("answer", "")
            if isinstance(answer_payload, dict)
            else str(answer_payload)
        )
        return {"latest_answer": answer_text}

    def evaluate_answer_node(state: MockInterviewState) -> dict[str, Any]:
        idx = state.get("current_index", 0)
        questions = list(state.get("questions", []))
        question = questions[idx] if idx < len(questions) else ""

        structured_llm = _get_llm().with_structured_output(MockInterviewEvaluation)
        chain = MOCK_INTERVIEW_EVAL_PROMPT | structured_llm
        ev: MockInterviewEvaluation = chain.invoke(
            {"question": question, "answer": state.get("latest_answer", "")}
        )
        history = list(state.get("evaluations", []))
        history.append({"question": question, "evaluation": ev.model_dump()})
        next_idx = idx + 1

        max_q = state.get("max_questions") or len(questions)
        is_adaptive = bool(state.get("adaptive", False))
        done = next_idx >= max_q if is_adaptive else next_idx >= len(questions)

        if is_adaptive and not done and next_idx >= len(questions):
            try:
                followup_prompt = (
                    f"You are a realistic {state.get('round_type', 'technical')} interviewer.\n"
                    f"Previous question: {question}\n"
                    f"Candidate answer: {state.get('latest_answer', '')[:1200]}\n"
                    f"Gaps/improvements noted: {', '.join(ev.improvements[:3])}\n"
                    f"Resume context: {state.get('resume_context', '')[:1000]}\n"
                    f"JD context: {state.get('jd_context', '')[:800]}\n"
                    "Ask ONE sharp, natural follow-up or next-topic interview question. "
                    "Return only the question text."
                )
                msg = _get_llm().invoke(followup_prompt)
                next_q_text = str(getattr(msg, "content", "") or "").strip()
                if next_q_text:
                    questions.append(next_q_text)
                else:
                    done = True
            except Exception:
                done = True

        return {
            "questions": questions,
            "evaluations": history,
            "current_index": next_idx,
            "completed": done,
        }

    def route_after_eval(state: MockInterviewState) -> str:
        return END if state.get("completed", False) else "ask_question"

    builder = StateGraph(MockInterviewState)
    builder.add_node("ask_question", ask_question_node)
    builder.add_node("evaluate_answer", evaluate_answer_node)

    builder.add_edge(START, "ask_question")
    builder.add_edge("ask_question", "evaluate_answer")
    builder.add_conditional_edges(
        "evaluate_answer",
        route_after_eval,
        {"ask_question": "ask_question", END: END},
    )

    return builder.compile(checkpointer=checkpointer or MemorySaver())
