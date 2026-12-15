"""SQLAlchemy ORM models. Import every model module here so Alembic can see them."""

from app.models.application import Application, ApplicationDocument, ApplicationStatusEvent
from app.models.ats_analysis import (
    AtsAnalysis,
    AtsKeywordResult,
    AtsRecommendation,
    AtsScoreComponent,
    AtsStructureCheck,
)
from app.models.auth_session import AuthSession
from app.models.base import Base, TimestampMixin
from app.models.candidate_profile import CandidateProfile
from app.models.embedding import CandidateEmbedding, JobEmbedding
from app.models.job import Job, JobSourceListing
from app.models.job_ingestion_run import JobIngestionRun
from app.models.job_match import JobMatch, MatchRun
from app.models.resume import Resume, ResumeStatus
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User

__all__ = [
    "Application",
    "ApplicationDocument",
    "ApplicationStatusEvent",
    "AtsAnalysis",
    "AtsKeywordResult",
    "AtsRecommendation",
    "AtsScoreComponent",
    "AtsStructureCheck",
    "AuthSession",
    "Base",
    "CandidateEmbedding",
    "CandidateProfile",
    "Job",
    "JobEmbedding",
    "JobIngestionRun",
    "JobMatch",
    "JobSourceListing",
    "MatchRun",
    "Resume",
    "ResumeExtraction",
    "ResumeStatus",
    "TimestampMixin",
    "User",
]
