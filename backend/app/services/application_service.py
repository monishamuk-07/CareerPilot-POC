"""Application tracker: create, list, update and delete applications, and record status changes.

Every query is scoped to the current user. Another user's application, resume,
ATS analysis or private job is reported exactly like one that does not exist.
CareerPilot records the user's own actions only: it never submits an
application or contacts anyone.
"""

import logging
import math
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ats.jd_analysis import clean_job_description
from app.models.application import Application, ApplicationSource, ApplicationStatus, ApplicationStatusEvent
from app.models.ats_analysis import AtsAnalysis
from app.models.job import Job
from app.models.resume import Resume
from app.models.user import User
from app.schemas.application import (
    APPLICATION_STATUSES,
    JOB_DETAIL_FIELDS,
    ApplicationCreate,
    ApplicationDetail,
    ApplicationList,
    ApplicationListParams,
    ApplicationSummary,
    ApplicationUpdate,
    LinkedAtsRead,
    LinkedResumeRead,
    StatusChange,
    StatusEventRead,
)
from app.services.ats_inputs import visible_job
from app.services.copilot_runtime import CopilotRuntime

logger = logging.getLogger(__name__)

# A status change may be dated slightly in the future (clock skew), but not more.
MAX_FUTURE_SKEW = timedelta(minutes=5)
EARLIEST_EVENT = datetime(2000, 1, 1, tzinfo=UTC)
MAX_LINKED_ATS = 10


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ApplicationNotFoundError(Exception):
    pass


class LinkedRecordNotFoundError(Exception):
    """A resume, ATS analysis or job that does not exist or belongs to someone else."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


class InvalidApplicationChange(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ApplicationService:
    def __init__(self, db: Session, runtime: CopilotRuntime) -> None:
        self._db = db
        self._runtime = runtime
        self._now = runtime.now()

    def now(self) -> datetime:
        return self._now

    # ------------------------------------------------------------------ ownership helpers
    def _get(self, user: User, application_id: uuid.UUID) -> Application:
        application = self._db.scalar(
            select(Application).where(Application.id == application_id, Application.user_id == user.id)
        )
        if application is None:
            raise ApplicationNotFoundError
        return application

    def get_owned(self, user: User, application_id: uuid.UUID) -> Application:
        return self._get(user, application_id)

    def _owned_resume(self, user: User, resume_id: uuid.UUID) -> Resume:
        resume = self._db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id))
        if resume is None:
            raise LinkedRecordNotFoundError("Resume")
        return resume

    def _owned_analysis(self, user: User, analysis_id: uuid.UUID) -> AtsAnalysis:
        analysis = self._db.scalar(
            select(AtsAnalysis).where(AtsAnalysis.id == analysis_id, AtsAnalysis.user_id == user.id)
        )
        if analysis is None:
            raise LinkedRecordNotFoundError("ATS analysis")
        return analysis

    def _clean_description(self, text: str) -> str:
        settings = self._runtime.settings
        return clean_job_description(text, min_chars=settings.ats_jd_min_chars, max_chars=settings.ats_jd_max_chars)

    def _occurred_at(self, value: datetime | None) -> datetime:
        if value is None:
            return self._now
        if value.tzinfo is None:
            raise InvalidApplicationChange("Give the date with a time zone.")
        if value > self._now + MAX_FUTURE_SKEW:
            raise InvalidApplicationChange("The date cannot be in the future.")
        if value < EARLIEST_EVENT:
            raise InvalidApplicationChange("The date is too far in the past.")
        return value

    # ------------------------------------------------------------------ create
    def create(self, user: User, payload: ApplicationCreate) -> tuple[Application, bool]:
        """Return ``(application, created)``. Tracking a job that is already tracked returns the existing one."""
        if payload.resume_id is not None:
            self._owned_resume(user, payload.resume_id)
        if payload.ats_analysis_id is not None:
            self._owned_analysis(user, payload.ats_analysis_id)

        if payload.job_id is not None:
            job = visible_job(self._db, payload.job_id, user.id)
            if job is None:
                raise LinkedRecordNotFoundError("Job")
            existing = self._existing_for_job(user, job.id)
            if existing is not None:
                return existing, False
            values: dict[str, Any] = {
                "source_type": ApplicationSource.JOB.value, "job_id": job.id, "job_title": job.title[:300],
                "company_name": (job.company_name or None) and job.company_name[:200],
                "location": (job.location or None) and job.location[:200],
                "application_url": job.application_url, "job_description": None,
            }
        else:
            values = {
                "source_type": ApplicationSource.CUSTOM.value, "job_id": None, "job_title": payload.job_title,
                "company_name": payload.company_name, "location": payload.location,
                "application_url": payload.application_url,
                "job_description": self._clean_description(payload.job_description or ""),
            }

        application = Application(
            user_id=user.id, status=payload.status, status_changed_at=self._now,
            applied_at=self._now if payload.status == ApplicationStatus.APPLIED.value else None,
            resume_id=payload.resume_id, ats_analysis_id=payload.ats_analysis_id, notes=payload.notes, **values,
        )
        self._db.add(application)
        try:
            self._db.flush()
        except IntegrityError:  # the same job tracked concurrently
            self._db.rollback()
            existing = self._existing_for_job(user, values["job_id"]) if values["job_id"] else None
            if existing is None:
                raise
            return existing, False
        self._db.add(ApplicationStatusEvent(
            application_id=application.id, user_id=user.id, from_status=None, to_status=payload.status,
            occurred_at=self._now, created_at=self._now,
        ))
        self._db.commit()
        logger.info("Application created: user_id=%s application_id=%s source=%s",
                    user.id, application.id, application.source_type)
        return application, True

    def _existing_for_job(self, user: User, job_id: uuid.UUID) -> Application | None:
        return self._db.scalar(
            select(Application).where(Application.user_id == user.id, Application.job_id == job_id)
        )

    # ------------------------------------------------------------------ update
    def update(self, user: User, application_id: uuid.UUID, payload: ApplicationUpdate) -> Application:
        application = self._get(user, application_id)
        fields = payload.model_fields_set
        if fields & JOB_DETAIL_FIELDS and application.source_type != ApplicationSource.CUSTOM.value:
            raise InvalidApplicationChange("The details of a saved job come from the job and cannot be edited here.")
        if "resume_id" in fields:
            if payload.resume_id is not None:
                self._owned_resume(user, payload.resume_id)
            application.resume_id = payload.resume_id
        if "ats_analysis_id" in fields:
            if payload.ats_analysis_id is not None:
                self._owned_analysis(user, payload.ats_analysis_id)
            application.ats_analysis_id = payload.ats_analysis_id
        if "applied_at" in fields:
            application.applied_at = (
                self._occurred_at(payload.applied_at) if payload.applied_at is not None else None
            )
        if "next_step_at" in fields:
            if payload.next_step_at is not None and payload.next_step_at.tzinfo is None:
                raise InvalidApplicationChange("Give the date with a time zone.")
            application.next_step_at = payload.next_step_at
        for name in ("notes", "next_step", "job_title", "company_name", "location", "application_url"):
            if name in fields:
                setattr(application, name, getattr(payload, name))
        if "job_description" in fields:
            application.job_description = self._clean_description(payload.job_description or "")
        application.updated_at = self._now
        self._db.commit()
        logger.info("Application updated: user_id=%s application_id=%s fields=%s",
                    user.id, application.id, ",".join(sorted(fields)))
        return application

    def change_status(self, user: User, application_id: uuid.UUID, change: StatusChange) -> Application:
        application = self._get(user, application_id)
        if change.status == application.status:
            raise InvalidApplicationChange(f"The application is already marked as {change.status}.")
        occurred_at = self._occurred_at(change.occurred_at)
        self._db.add(ApplicationStatusEvent(
            application_id=application.id, user_id=user.id, from_status=application.status, to_status=change.status,
            note=change.note, occurred_at=occurred_at, created_at=self._now,
        ))
        application.status = change.status
        application.status_changed_at = occurred_at
        if change.status == ApplicationStatus.APPLIED.value and application.applied_at is None:
            application.applied_at = occurred_at
        application.updated_at = self._now
        self._db.commit()
        logger.info("Application status changed: user_id=%s application_id=%s to=%s",
                    user.id, application.id, change.status)
        return application

    def delete(self, user: User, application_id: uuid.UUID) -> None:
        application = self._get(user, application_id)
        self._db.delete(application)
        self._db.commit()
        logger.info("Application deleted: user_id=%s application_id=%s", user.id, application_id)

    # ------------------------------------------------------------------ reading
    def _resumes(self, user: User, ids: set[uuid.UUID]) -> dict[uuid.UUID, Resume]:
        if not ids:
            return {}
        rows = self._db.scalars(select(Resume).where(Resume.id.in_(ids), Resume.user_id == user.id))
        return {row.id: row for row in rows}

    def _analyses(self, user: User, ids: set[uuid.UUID]) -> dict[uuid.UUID, AtsAnalysis]:
        if not ids:
            return {}
        rows = self._db.scalars(select(AtsAnalysis).where(AtsAnalysis.id.in_(ids), AtsAnalysis.user_id == user.id))
        return {row.id: row for row in rows}

    def _jobs(self, ids: set[uuid.UUID]) -> dict[uuid.UUID, Job]:
        if not ids:
            return {}
        return {row.id: row for row in self._db.scalars(select(Job).where(Job.id.in_(ids)))}

    def _summary_values(
        self, row: Application, resume: Resume | None, analysis: AtsAnalysis | None, job: Job | None
    ) -> dict[str, Any]:
        return {
            "id": row.id, "status": row.status, "source_type": row.source_type, "job_id": row.job_id,
            "job_available": row.source_type == ApplicationSource.CUSTOM.value or (job is not None and job.is_active),
            "job_title": row.job_title, "company_name": row.company_name, "location": row.location,
            "application_url": row.application_url,
            "resume": LinkedResumeRead(id=resume.id, original_filename=resume.original_filename,
                                       processing_status=resume.processing_status) if resume else None,
            "ats_analysis_id": analysis.id if analysis else None,
            "ats_score": analysis.overall_score if analysis else None,
            "ats_label": analysis.label if analysis else None,
            "status_changed_at": row.status_changed_at, "applied_at": row.applied_at, "next_step": row.next_step,
            "next_step_at": row.next_step_at, "created_at": row.created_at, "updated_at": row.updated_at,
        }

    def list_applications(self, user: User, params: ApplicationListParams) -> ApplicationList:
        conditions: list[Any] = [Application.user_id == user.id]
        if params.status:
            conditions.append(Application.status.in_(params.status))
        if params.q:
            pattern = f"%{_escape_like(params.q.lower())}%"
            conditions.append(or_(
                func.lower(Application.job_title).like(pattern, escape="\\"),
                func.lower(func.coalesce(Application.company_name, "")).like(pattern, escape="\\"),
            ))
        order = {
            "updated": [Application.updated_at.desc()],
            "created": [Application.created_at.desc()],
            "status_changed": [Application.status_changed_at.desc()],
            # Upcoming steps first; applications without a next step last.
            "next_step": [case((Application.next_step_at.is_(None), 1), else_=0), Application.next_step_at.asc()],
        }[params.sort]
        total = self._db.scalar(select(func.count()).select_from(Application).where(*conditions)) or 0
        rows = list(self._db.scalars(
            select(Application).where(*conditions).order_by(*order, Application.id.desc())
            .offset((params.page - 1) * params.page_size).limit(params.page_size)
        ))
        resumes = self._resumes(user, {row.resume_id for row in rows if row.resume_id})
        analyses = self._analyses(user, {row.ats_analysis_id for row in rows if row.ats_analysis_id})
        jobs = self._jobs({row.job_id for row in rows if row.job_id})
        items = [
            ApplicationSummary(**self._summary_values(
                row, resumes.get(row.resume_id) if row.resume_id else None,
                analyses.get(row.ats_analysis_id) if row.ats_analysis_id else None,
                jobs.get(row.job_id) if row.job_id else None,
            ))
            for row in rows
        ]
        counts = dict.fromkeys(APPLICATION_STATUSES, 0)
        for status, count in self._db.execute(
            select(Application.status, func.count()).where(Application.user_id == user.id).group_by(Application.status)
        ).all():
            counts[status] = count
        return ApplicationList(items=items, page=params.page, page_size=params.page_size, total=total,
                               total_pages=max(1, math.ceil(total / params.page_size)), counts=counts)  # type: ignore[arg-type]

    def detail(self, user: User, application_id: uuid.UUID) -> ApplicationDetail:
        return self.detail_of(user, self._get(user, application_id))

    def detail_of(self, user: User, row: Application) -> ApplicationDetail:
        resume = self._resumes(user, {row.resume_id}).get(row.resume_id) if row.resume_id else None
        job = self._jobs({row.job_id}).get(row.job_id) if row.job_id else None
        related_conditions = [AtsAnalysis.id == row.ats_analysis_id] if row.ats_analysis_id else []
        if row.job_id is not None:
            related_conditions.append(AtsAnalysis.job_id == row.job_id)
        related: list[AtsAnalysis] = []
        if related_conditions:
            related = list(self._db.scalars(
                select(AtsAnalysis).where(AtsAnalysis.user_id == user.id, or_(*related_conditions))
                .order_by(AtsAnalysis.created_at.desc()).limit(MAX_LINKED_ATS)
            ))
        linked = next((item for item in related if item.id == row.ats_analysis_id), None)
        if row.ats_analysis_id and linked is None:  # older than the most recent ones
            linked = self._analyses(user, {row.ats_analysis_id}).get(row.ats_analysis_id)
            if linked is not None:
                related.append(linked)
        events = self._db.scalars(
            select(ApplicationStatusEvent).where(ApplicationStatusEvent.application_id == row.id)
            # Recording order keeps the from/to chain intact when a change is back-dated.
            .order_by(ApplicationStatusEvent.created_at.desc(), ApplicationStatusEvent.id.desc())
        )
        return ApplicationDetail(
            **self._summary_values(row, resume, linked, job),
            job_description=row.job_description,
            notes=row.notes,
            events=[StatusEventRead(id=event.id, from_status=event.from_status, to_status=event.to_status,  # type: ignore[arg-type]
                                    note=event.note, occurred_at=event.occurred_at, created_at=event.created_at)
                    for event in events],
            ats_analyses=[LinkedAtsRead(id=item.id, status=item.status, resume_id=item.resume_id,  # type: ignore[arg-type]
                                        overall_score=item.overall_score, label=item.label,  # type: ignore[arg-type]
                                        created_at=item.created_at, linked=item.id == row.ats_analysis_id)
                          for item in related],
        )
