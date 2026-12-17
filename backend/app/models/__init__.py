"""ORM model registry."""

from app.models.application import (
    Analysis,
    ApplicationActivity,
    GeneratedArtifact,
    InterviewAnswer,
    InterviewPrepSession,
    InterviewQuestion,
    InterviewSession,
    JobApplication,
    JobDescription,
    LearningItem,
    LearningPlan,
)
from app.models.base import Base
from app.models.career import (
    CareerProfile,
    ProfileFact,
    ResumeDocument,
    ResumeVersion,
    UploadedFile,
)
from app.models.conversation import ChatMessage, Conversation, WorkflowRun
from app.models.rag import DocumentChunk
from app.models.user import AuditLog, ConsentRecord, User, UserSession

__all__ = [
    "Analysis",
    "ApplicationActivity",
    "AuditLog",
    "Base",
    "CareerProfile",
    "ChatMessage",
    "ConsentRecord",
    "Conversation",
    "DocumentChunk",
    "GeneratedArtifact",
    "InterviewAnswer",
    "InterviewPrepSession",
    "InterviewQuestion",
    "InterviewSession",
    "JobApplication",
    "JobDescription",
    "LearningItem",
    "LearningPlan",
    "ProfileFact",
    "ResumeDocument",
    "ResumeVersion",
    "UploadedFile",
    "User",
    "UserSession",
    "WorkflowRun",
]
