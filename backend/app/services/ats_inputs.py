"""Loading and fingerprinting the inputs of an ATS analysis (resume and job description).

Used when an analysis is requested, when it is processed in the background, and
when it is read (to tell whether it is out of date), so the rules live in one place.
"""

import uuid
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ats.resume_facts import resume_fingerprint
from app.ats.text import fingerprint
from app.models.job import Job
from app.models.resume import Resume, ResumeStatus
from app.models.resume_extraction import ResumeExtraction
from app.schemas.resume_extraction import CandidateProfileData, upgrade_profile_data

# The AI step failed but the text was extracted: the analysis can run on the text alone.
TEXT_ONLY_ERROR_CODES = frozenset({"llm_not_configured", "llm_timeout", "llm_unavailable", "llm_invalid_output"})


class AnalysisInputError(Exception):
    """The inputs cannot be analysed. ``code`` and ``message`` are safe to show and to store."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ResumeInput:
    resume: Resume
    extraction: ResumeExtraction | None
    data: CandidateProfileData | None

    @property
    def text(self) -> str:
        return self.resume.extracted_text or ""

    @property
    def fingerprint(self) -> str:
        return resume_fingerprint(
            self.resume.sha256,
            self.text,
            self.extraction.data if self.extraction is not None else None,
            self.extraction.schema_version if self.extraction is not None else None,
        )


def check_resume_eligible(resume: Resume) -> None:
    status = resume.processing_status
    if status in (ResumeStatus.UPLOADED.value, ResumeStatus.PROCESSING.value):
        raise AnalysisInputError(
            "resume_processing", "This resume is still being processed. Try again when processing has finished."
        )
    if status == ResumeStatus.FAILED.value:
        if resume.error_code == "scanned_document":
            raise AnalysisInputError(
                "resume_scanned",
                "This resume looks scanned or image-only, so its text cannot be read. ATS analysis needs a PDF "
                "with selectable text or a Word (.docx) file.",
            )
        if not (resume.extracted_text and resume.error_code in TEXT_ONLY_ERROR_CODES):
            raise AnalysisInputError(
                "resume_unreadable", "This resume could not be read. Upload it again or try another file."
            )
    if not (resume.extracted_text or "").strip():
        raise AnalysisInputError("resume_unreadable", "No text was extracted from this resume.")


def load_resume_input(session: Session, resume_id: uuid.UUID, user_id: uuid.UUID) -> ResumeInput | None:
    """The user's resume with its extraction, or None when it does not exist or is not theirs."""
    resume = session.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id))
    if resume is None:
        return None
    extraction = session.scalar(
        select(ResumeExtraction).where(ResumeExtraction.resume_id == resume.id, ResumeExtraction.user_id == user_id)
    )
    data: CandidateProfileData | None = None
    if extraction is not None:
        try:
            data = upgrade_profile_data(extraction.schema_version, extraction.data)
        except (ValueError, ValidationError):
            data = None  # unreadable stored extraction: analyse the text alone
    return ResumeInput(resume, extraction, data)


def visible_job(session: Session, job_id: uuid.UUID, user_id: uuid.UUID) -> Job | None:
    """A shared job, or a manual job owned by this user. Another user's job is treated as missing."""
    return session.scalar(
        select(Job).where(Job.id == job_id, or_(Job.owner_user_id.is_(None), Job.owner_user_id == user_id))
    )


def job_fingerprint(job: Job) -> str:
    return fingerprint(
        "job", job.title, job.description, job.description_is_snippet, sorted(job.required_skills or []),
        sorted(job.preferred_skills or []), list(job.responsibilities or []), job.experience_min, job.experience_max,
    )


def custom_fingerprint(title: str | None, text: str) -> str:
    return fingerprint("custom", title or "", text)
