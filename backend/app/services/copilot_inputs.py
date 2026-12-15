"""Loading the inputs of a draft (the job and the verified facts), shared by requests, the runner and reads.

Used when a draft is requested (to refuse early), when it is generated, and when
it is read (to tell whether it is out of date), so the rules live in one place.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.context import JobContext
from app.copilot.facts import CandidateFacts, build_facts
from app.models.application import Application, ApplicationSource
from app.models.ats_analysis import AtsAnalysis, AtsKeywordResult, AtsStatus
from app.models.user import User
from app.services.ats_inputs import visible_job
from app.services.profile_service import ProfileService

MIN_JD_CHARS = 100


class DraftInputError(Exception):
    """The draft cannot be generated. ``code`` and ``message`` are safe to show and to store."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def job_text(session: Session, application: Application) -> str | None:
    """The job description to write from, or None when the saved job was removed or has no description."""
    if application.source_type == ApplicationSource.CUSTOM.value:
        return application.job_description
    if application.job_id is None:
        return None
    job = visible_job(session, application.job_id, application.user_id)
    if job is None or not job.description or len(job.description.strip()) < MIN_JD_CHARS:
        return None
    return job.description


def load_job_context(session: Session, application: Application) -> JobContext:
    text = job_text(session, application)
    if text is None:
        if application.source_type == ApplicationSource.JOB.value and application.job_id is None:
            raise DraftInputError("job_removed", "The saved job was removed, so there is no description to write from.")
        raise DraftInputError("job_description_missing",
                              "This job has no description to write from. Track it with a pasted description instead.")
    return JobContext.build(application.job_title, application.company_name, text, _missing_keywords(session, application))


def jd_fingerprint(session: Session, application: Application) -> str | None:
    """Fingerprint of the job inputs as they are now (None when the job can no longer be used)."""
    text = job_text(session, application)
    return None if text is None else JobContext(application.job_title, application.company_name, text).fingerprint


def _missing_keywords(session: Session, application: Application) -> list[str]:
    if application.ats_analysis_id is None:
        return []
    analysis = session.scalar(select(AtsAnalysis).where(
        AtsAnalysis.id == application.ats_analysis_id, AtsAnalysis.user_id == application.user_id,
        AtsAnalysis.status == AtsStatus.SUCCEEDED.value,
    ))
    if analysis is None:
        return []
    rows = session.scalars(
        select(AtsKeywordResult.keyword)
        .where(AtsKeywordResult.analysis_id == analysis.id, AtsKeywordResult.match_type == "missing")
        .order_by(AtsKeywordResult.position)
    )
    return list(rows)[:20]


def load_facts(session: Session, user: User, max_chars: int) -> CandidateFacts:
    """The verified facts from the user's career profile, limited to what may be sent to the model."""
    return build_facts(ProfileService(session).get_profile(user)).limited(max_chars)


def load_facts_for(session: Session, user_id: uuid.UUID, max_chars: int) -> CandidateFacts:
    user = session.get(User, user_id)
    if user is None:
        raise DraftInputError("user_missing", "The account no longer exists.")
    return load_facts(session, user, max_chars)
