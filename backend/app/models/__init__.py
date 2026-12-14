"""SQLAlchemy ORM models. Import every model module here so Alembic can see them."""

from app.models.auth_session import AuthSession
from app.models.base import Base, TimestampMixin
from app.models.candidate_profile import CandidateProfile
from app.models.job import Job, JobSourceListing
from app.models.job_ingestion_run import JobIngestionRun
from app.models.resume import Resume, ResumeStatus
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User

__all__ = [
    "AuthSession",
    "Base",
    "CandidateProfile",
    "Job",
    "JobIngestionRun",
    "JobSourceListing",
    "Resume",
    "ResumeExtraction",
    "ResumeStatus",
    "TimestampMixin",
    "User",
]
