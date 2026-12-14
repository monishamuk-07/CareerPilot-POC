"""ATS analyses for the signed-in user: request, list, read, retry, re-run, delete.

Every query is scoped to the user from the verified session. Another user's
analysis, resume, or private job is indistinguishable from one that does not
exist. Staleness is computed on read by comparing the stored fingerprints with
the current resume, job, and scoring settings.
"""

import logging
import math
import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ats.jd_analysis import InvalidJobDescription, analyze_job_description, clean_job_description
from app.ats.schemas import JDRequirements
from app.models.ats_analysis import ACTIVE_ATS_STATUSES, AtsAnalysis, AtsSource, AtsStatus
from app.models.job import Job
from app.models.resume import Resume
from app.models.user import User
from app.schemas.ats import (
    AIRead,
    AnalysisDetail,
    AnalysisList,
    AnalysisListParams,
    AnalysisSummary,
    AnalyzeRequest,
    CheckRead,
    ComponentRead,
    EducationRead,
    ExperienceRead,
    FormulaRead,
    KeywordRead,
    RecommendationRead,
    ResponsibilityRead,
    SkillsRead,
    YearsRead,
)
from app.schemas.match import RelevantRole
from app.services.ats_inputs import (
    AnalysisInputError,
    ResumeInput,
    check_resume_eligible,
    custom_fingerprint,
    job_fingerprint,
    load_resume_input,
    visible_job,
)
from app.services.ats_runner import stale_after
from app.services.ats_runtime import AtsRuntime

logger = logging.getLogger(__name__)

# Failures that a retry cannot fix: the user has to change the resume or the job description.
PERMANENT_ERRORS = frozenset({"resume_scanned", "resume_unreadable", "resume_unavailable", "job_unavailable",
                              "jd_no_requirements"})

FORMULA_DESCRIPTION = (
    "An independent estimate of how well your resume's text covers this job description: required keyword "
    "coverage, technical skill alignment, experience alignment, project and responsibility relevance, and resume "
    "structure, each scored 0-100 and weighted. It is not the score of any employer's applicant tracking system "
    "and does not predict whether you will be shortlisted or hired."
)
BASE_LIMITATIONS = [
    "This is an independent estimate, not the score of any employer's applicant tracking system. Real systems are "
    "configured differently by each employer, and passing them does not guarantee an interview or a job offer.",
    "Only the text extracted from your file is analysed. Visual layout (columns, tables, text boxes, images, "
    "headers and footers) is not assessed.",
    "Scanned or image-only resumes cannot be analysed: no text recognition (OCR) is performed.",
    "Skills are recognised with CareerPilot's skill vocabulary; other terms are matched only as literal words.",
    "Responsibilities are compared by shared words and skills, not by meaning.",
]


class AnalysisNotFoundError(Exception):
    pass


class ResumeNotFoundError(Exception):
    pass


class JobNotFoundError(Exception):
    pass


class TooManyActiveAnalysesError(Exception):
    pass


class AnalysisNotRetryableError(Exception):
    pass


class AnalysisBusyError(Exception):
    pass


class AnalysisNotReadyError(Exception):
    pass


def _components(analysis: AtsAnalysis) -> list[ComponentRead]:
    return [
        ComponentRead(
            name=item.component,  # type: ignore[arg-type]
            score=item.score,
            status="known" if item.score is not None else "unknown",
            weight=item.weight,
            contribution=item.contribution,
            explanation=list(item.explanation or []),
        )
        for item in analysis.components
    ]


class AtsService:
    def __init__(self, db: Session, runtime: AtsRuntime) -> None:
        self._db = db
        self._runtime = runtime
        self._now = runtime.now()

    # ------------------------------------------------------------------ requesting
    def request(self, user: User, payload: AnalyzeRequest) -> tuple[AtsAnalysis, bool]:
        """Return ``(analysis, created)``. An identical queued or running analysis is reused."""
        resume_input = load_resume_input(self._db, payload.resume_id, user.id)
        if resume_input is None:
            raise ResumeNotFoundError
        check_resume_eligible(resume_input.resume)

        settings = self._runtime.settings
        if payload.job_id is not None:
            job = visible_job(self._db, payload.job_id, user.id)
            if job is None:
                raise JobNotFoundError
            values: dict[str, Any] = {
                "source_type": AtsSource.JOB.value, "job_id": job.id, "job_title": job.title[:300],
                "company_name": job.company_name, "job_description": None,
            }
            jd_fp = job_fingerprint(job)
        else:
            text = clean_job_description(
                payload.job_description or "", min_chars=settings.ats_jd_min_chars, max_chars=settings.ats_jd_max_chars
            )
            title = payload.job_title or analyze_job_description(text).job_title
            values = {
                "source_type": AtsSource.CUSTOM.value, "job_id": None, "job_title": title[:300] if title else None,
                "company_name": payload.company_name, "job_description": text,
            }
            jd_fp = custom_fingerprint(values["job_title"], text)
        return self._create(user, resume_input, jd_fp, values)

    def _create(
        self, user: User, resume_input: ResumeInput, jd_fp: str, values: dict[str, Any]
    ) -> tuple[AtsAnalysis, bool]:
        resume_id = resume_input.resume.id
        existing = self._db.scalar(
            select(AtsAnalysis).where(
                AtsAnalysis.user_id == user.id, AtsAnalysis.resume_id == resume_id,
                AtsAnalysis.jd_fingerprint == jd_fp, AtsAnalysis.status.in_(ACTIVE_ATS_STATUSES),
            )
        )
        if existing is not None:
            if not self._is_stalled(existing):
                return existing, False
            self._abandon(existing)

        active = self._db.scalar(
            select(func.count()).select_from(AtsAnalysis).where(
                AtsAnalysis.user_id == user.id, AtsAnalysis.status.in_(ACTIVE_ATS_STATUSES)
            )
        ) or 0
        if active >= self._runtime.settings.ats_max_active_per_user:
            raise TooManyActiveAnalysesError

        analysis = AtsAnalysis(
            user_id=user.id, resume_id=resume_id, status=AtsStatus.QUEUED.value,
            resume_fingerprint=resume_input.fingerprint, jd_fingerprint=jd_fp,
            scoring_version=self._runtime.config.version, **values,
        )
        self._db.add(analysis)
        try:
            self._db.commit()
        except IntegrityError:  # an identical request created one at the same moment
            self._db.rollback()
            existing = self._db.scalar(
                select(AtsAnalysis).where(
                    AtsAnalysis.user_id == user.id, AtsAnalysis.resume_id == resume_id,
                    AtsAnalysis.jd_fingerprint == jd_fp, AtsAnalysis.status.in_(ACTIVE_ATS_STATUSES),
                )
            )
            if existing is None:
                raise
            return existing, False
        self._db.refresh(analysis)
        logger.info("ATS analysis requested: user_id=%s analysis_id=%s source=%s",
                    user.id, analysis.id, analysis.source_type)
        return analysis, True

    def rerun(self, user: User, analysis_id: uuid.UUID) -> tuple[AtsAnalysis, bool]:
        """Analyse the same resume and job description again, keeping the earlier result in the history."""
        previous = self._get(user, analysis_id)
        if previous.source_type == AtsSource.JOB.value:
            if previous.job_id is None:
                raise AnalysisInputError("job_unavailable", "The job is no longer available.")
            return self.request(user, AnalyzeRequest(resume_id=previous.resume_id, job_id=previous.job_id))
        return self.request(
            user,
            AnalyzeRequest(
                resume_id=previous.resume_id, job_description=previous.job_description,
                job_title=previous.job_title, company_name=previous.company_name,
            ),
        )

    def retry(self, user: User, analysis_id: uuid.UUID) -> AtsAnalysis:
        """Put a failed (or abandoned) analysis back in the queue, in place."""
        analysis = self._get(user, analysis_id)
        if not self._can_retry(analysis):
            raise AnalysisNotRetryableError
        analysis.status = AtsStatus.QUEUED.value
        analysis.error_code = None
        analysis.error_message = None
        analysis.started_at = None
        analysis.finished_at = None
        try:
            self._db.commit()
        except IntegrityError:  # an identical analysis is already queued
            self._db.rollback()
            raise AnalysisBusyError from None
        self._db.refresh(analysis)
        logger.info("ATS analysis retry requested: user_id=%s analysis_id=%s", user.id, analysis.id)
        return analysis

    def delete(self, user: User, analysis_id: uuid.UUID) -> None:
        analysis = self._get(user, analysis_id)
        if analysis.status == AtsStatus.RUNNING.value and not self._is_stalled(analysis):
            raise AnalysisBusyError
        self._db.delete(analysis)
        self._db.commit()
        logger.info("ATS analysis deleted: user_id=%s analysis_id=%s", user.id, analysis_id)

    # ------------------------------------------------------------------ helpers
    def _get(self, user: User, analysis_id: uuid.UUID) -> AtsAnalysis:
        analysis = self._db.scalar(
            select(AtsAnalysis).where(AtsAnalysis.id == analysis_id, AtsAnalysis.user_id == user.id)
        )
        if analysis is None:
            raise AnalysisNotFoundError
        return analysis

    def _is_stalled(self, analysis: AtsAnalysis) -> bool:
        if analysis.status not in ACTIVE_ATS_STATUSES:
            return False
        since = analysis.started_at or analysis.created_at
        return since is not None and self._now - since > stale_after(self._runtime)

    def _abandon(self, analysis: AtsAnalysis) -> None:
        analysis.status = AtsStatus.FAILED.value
        analysis.finished_at = self._now
        analysis.error_code = "abandoned"
        analysis.error_message = "The analysis did not finish in time and was stopped."
        self._db.commit()

    def _can_retry(self, analysis: AtsAnalysis) -> bool:
        if analysis.status == AtsStatus.FAILED.value:
            return analysis.error_code not in PERMANENT_ERRORS
        return self._is_stalled(analysis)

    def _stale_reasons(
        self, analysis: AtsAnalysis, resume_fp: str | None, job: Job | None
    ) -> list[str]:
        if analysis.status != AtsStatus.SUCCEEDED.value:
            return []
        reasons: list[str] = []
        if resume_fp is not None and resume_fp != analysis.resume_fingerprint:
            reasons.append("resume_changed")
        if analysis.source_type == AtsSource.JOB.value:
            if job is None:
                reasons.append("job_removed")
            elif job_fingerprint(job) != analysis.jd_fingerprint:
                reasons.append("job_changed")
        if analysis.scoring_version != self._runtime.config.version:
            reasons.append("scoring_changed")
        return reasons

    def _summary(
        self, analysis: AtsAnalysis, resume: Resume | None, resume_fp: str | None, job: Job | None
    ) -> dict[str, Any]:
        reasons = self._stale_reasons(analysis, resume_fp, job)
        return {
            "id": analysis.id,
            "status": analysis.status,
            "source_type": analysis.source_type,
            "resume_id": analysis.resume_id,
            "resume_filename": resume.original_filename if resume else "",
            "job_id": analysis.job_id,
            "job_title": analysis.job_title,
            "company_name": analysis.company_name,
            "overall_score": analysis.overall_score,
            "label": analysis.label,
            "error_code": analysis.error_code,
            "error_message": analysis.error_message,
            "is_stale": bool(reasons),
            "stale_reasons": reasons,
            "is_stalled": self._is_stalled(analysis),
            "can_retry": self._can_retry(analysis),
            "ai_status": analysis.ai_status,
            "attempts": analysis.attempts,
            "created_at": analysis.created_at,
            "started_at": analysis.started_at,
            "finished_at": analysis.finished_at,
        }

    def _context(self, user: User, analyses: list[AtsAnalysis]) -> tuple[
        dict[uuid.UUID, Resume], dict[uuid.UUID, str], dict[uuid.UUID, Job]
    ]:
        resumes: dict[uuid.UUID, Resume] = {}
        fingerprints: dict[uuid.UUID, str] = {}
        for resume_id in {item.resume_id for item in analyses}:
            loaded = load_resume_input(self._db, resume_id, user.id)
            if loaded is not None:
                resumes[resume_id] = loaded.resume
                fingerprints[resume_id] = loaded.fingerprint
        job_ids = {item.job_id for item in analyses if item.job_id is not None}
        jobs = {job.id: job for job in (visible_job(self._db, job_id, user.id) for job_id in job_ids) if job}
        return resumes, fingerprints, jobs

    def summary_read(self, user: User, analysis: AtsAnalysis) -> AnalysisSummary:
        resumes, fingerprints, jobs = self._context(user, [analysis])
        return AnalysisSummary(**self._summary(
            analysis, resumes.get(analysis.resume_id), fingerprints.get(analysis.resume_id),
            jobs.get(analysis.job_id) if analysis.job_id else None,
        ))

    # ------------------------------------------------------------------ reads
    def list_analyses(self, user: User, params: AnalysisListParams) -> AnalysisList:
        conditions = [AtsAnalysis.user_id == user.id]
        if params.resume_id is not None:
            conditions.append(AtsAnalysis.resume_id == params.resume_id)
        if params.status:
            conditions.append(AtsAnalysis.status.in_(params.status))
        total = self._db.scalar(select(func.count()).select_from(AtsAnalysis).where(*conditions)) or 0
        rows = list(self._db.scalars(
            select(AtsAnalysis).where(*conditions)
            .order_by(AtsAnalysis.created_at.desc(), AtsAnalysis.id.desc())
            .offset((params.page - 1) * params.page_size).limit(params.page_size)
        ))
        resumes, fingerprints, jobs = self._context(user, rows)
        items = [
            AnalysisSummary(**self._summary(
                row, resumes.get(row.resume_id), fingerprints.get(row.resume_id),
                jobs.get(row.job_id) if row.job_id else None,
            ))
            for row in rows
        ]
        return AnalysisList(
            items=items, page=params.page, page_size=params.page_size, total=total,
            total_pages=max(1, math.ceil(total / params.page_size)),
        )

    def get(self, user: User, analysis_id: uuid.UUID) -> AnalysisDetail:
        analysis = self._get(user, analysis_id)
        resumes, fingerprints, jobs = self._context(user, [analysis])
        summary = self._summary(
            analysis, resumes.get(analysis.resume_id), fingerprints.get(analysis.resume_id),
            jobs.get(analysis.job_id) if analysis.job_id else None,
        )
        details = analysis.details or {}
        requirements: JDRequirements | None = None
        if analysis.jd_requirements:
            try:
                requirements = JDRequirements.model_validate(analysis.jd_requirements)
            except ValidationError:
                requirements = None
        keywords = [
            KeywordRead(keyword=item.keyword, kind=item.kind, importance=item.importance,  # type: ignore[arg-type]
                        match_type=item.match_type, credit=item.credit, sections=list(item.sections or []))  # type: ignore[arg-type]
            for item in analysis.keywords
        ]
        experience = details.get("experience") or {}
        ai = details.get("ai")
        weights = self._runtime.config.weights()
        return AnalysisDetail(
            **summary,
            summary=list(details.get("summary") or []),
            components=_components(analysis),
            keywords=keywords,
            matched_keywords=[k.keyword for k in keywords if k.match_type in ("exact", "synonym")],
            partial_keywords=[k.keyword for k in keywords if k.match_type == "contextual"],
            missing_keywords=[k.keyword for k in keywords if k.match_type == "missing"],
            keyword_basis=details.get("keyword_basis") or "none",
            skills=SkillsRead.model_validate(details.get("skills") or {"basis": "none", "rows": []}),
            experience=ExperienceRead(
                years=YearsRead.model_validate(experience["years"]) if experience.get("years") else None,
                education=EducationRead.model_validate(experience["education"]) if experience.get("education") else None,
                relevant_roles=[RelevantRole.model_validate(role) for role in experience.get("relevant_roles") or []],
            ),
            responsibilities=[
                ResponsibilityRead.model_validate(row) for row in (details.get("relevance") or {}).get("rows", [])
            ],
            structure_checks=[
                CheckRead(id=item.check_id, label=item.label, status=item.status,  # type: ignore[arg-type]
                          message=item.message, weight=item.weight, details=dict(item.details or {}))
                for item in analysis.checks
            ],
            recommendations=[
                RecommendationRead(
                    category=item.category, origin=item.origin,  # type: ignore[arg-type]
                    current_content=item.current_content, issue=item.issue, suggestion=item.suggestion,
                    reason=item.reason, related_requirement=item.related_requirement,
                    requires_verification=item.requires_verification,
                )
                for item in analysis.recommendations
            ],
            requirements=requirements,
            unknown_components=list(details.get("unknown_components") or []),
            unknown_component_value=details.get("unknown_component_value"),
            data_completeness=analysis.data_completeness,
            text_only=bool(details.get("text_only", False)),
            ai=AIRead(
                status=ai.get("status", "disabled"), provider=analysis.llm_provider, model=analysis.llm_model,
                jd_enrichment=ai.get("jd_enrichment"), suggestions=ai.get("suggestions"),
            ) if ai else None,
            formula=FormulaRead(
                weights=weights, unknown_component_score=self._runtime.config.unknown_score,
                scoring_version=analysis.scoring_version, description=FORMULA_DESCRIPTION,
            ),
            limitations=self._limitations(analysis, requirements, bool(details.get("text_only", False))),
        )

    def _limitations(self, analysis: AtsAnalysis, requirements: JDRequirements | None, text_only: bool) -> list[str]:
        items = list(BASE_LIMITATIONS)
        if text_only:
            items.append("This resume has no AI extraction, so work dates could not be measured and sections were "
                         "found from headings only.")
        if requirements is not None and requirements.description_is_snippet:
            items.append("Only an excerpt of the job description was available.")
        if requirements is not None and requirements.ai_enriched:
            items.append("Some requirements were identified by AI; each was checked against the job description text.")
        if any(item.origin == "ai" for item in analysis.recommendations):
            items.append("AI suggestions can be wrong. Only add information that is true; suggestions marked "
                         "\"verify\" introduce something your resume does not yet show.")
        return items

    def report_detail(self, user: User, analysis_id: uuid.UUID) -> AnalysisDetail:
        detail = self.get(user, analysis_id)
        if detail.status != AtsStatus.SUCCEEDED.value:
            raise AnalysisNotReadyError
        return detail

    def now(self) -> datetime:
        return self._now


__all__ = [
    "AnalysisBusyError",
    "AnalysisInputError",
    "AnalysisNotFoundError",
    "AnalysisNotReadyError",
    "AnalysisNotRetryableError",
    "AtsService",
    "InvalidJobDescription",
    "JobNotFoundError",
    "ResumeNotFoundError",
    "TooManyActiveAnalysesError",
]
