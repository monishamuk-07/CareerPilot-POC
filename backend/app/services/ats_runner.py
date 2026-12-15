"""Run one ATS analysis (the background part).

1. Claim the analysis atomically (queued -> running): a duplicate or redelivered
   task finds nothing to claim and does nothing.
2. Re-check the inputs: the resume must still be readable, the job still visible.
3. Analyse the job description (rules, then optional AI enrichment that is
   validated against the text).
4. Read the resume (text sections plus the AI extraction when there is one),
   run the structure checks and the scoring engine (no AI involved).
5. Build rule-based recommendations, then optional AI suggestions that are
   validated against the resume.
6. Replace the stored results in one transaction and record the fingerprints of
   the inputs actually used.

Database errors that can pass (a dropped connection) put the analysis back in
the queue for a Celery retry; on the last attempt, or for any other problem, it
is marked failed with a code and a safe message. Logs carry ids and codes only,
never resume text, job text, prompts or model output.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.ats.ai import AIOutcome, AtsAI
from app.ats.jd_analysis import analyze_job_description, requirements_from_job
from app.ats.recommendations import rule_recommendations
from app.ats.resume_facts import build_resume_facts
from app.ats.schemas import JDRequirements
from app.ats.scoring import COMPONENTS, score_resume
from app.ats.structure import run_structure_checks
from app.ats.text import key
from app.models.ats_analysis import (
    AtsAnalysis,
    AtsKeywordResult,
    AtsRecommendation,
    AtsScoreComponent,
    AtsSource,
    AtsStatus,
    AtsStructureCheck,
)
from app.services.ats_inputs import (
    AnalysisInputError,
    check_resume_eligible,
    custom_fingerprint,
    job_fingerprint,
    load_resume_input,
    visible_job,
)
from app.services.ats_runtime import AtsRuntime

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AtsOutcome:
    analysis_id: uuid.UUID
    status: str  # succeeded | failed | requeued | skipped
    error_code: str | None = None


def stale_after(runtime: AtsRuntime) -> timedelta:
    """How long an analysis may stay queued or running before it is considered abandoned."""
    settings = runtime.settings
    per_attempt = settings.ats_task_time_limit_seconds + 120
    return timedelta(seconds=per_attempt * (settings.ats_task_max_retries + 1) + 600)


class AtsRunner:
    def __init__(self, runtime: AtsRuntime) -> None:
        self._runtime = runtime

    def process(self, analysis_id: uuid.UUID, *, final_attempt: bool = True) -> AtsOutcome:
        with self._runtime.session_factory() as session:
            claimed = session.execute(
                update(AtsAnalysis)
                .where(AtsAnalysis.id == analysis_id, AtsAnalysis.status == AtsStatus.QUEUED.value)
                .values(
                    status=AtsStatus.RUNNING.value,
                    started_at=self._runtime.now(),
                    attempts=AtsAnalysis.attempts + 1,
                    updated_at=self._runtime.now(),
                )
                .execution_options(synchronize_session=False)
            )
            session.commit()
            if claimed.rowcount != 1:
                logger.info("ATS analysis not claimable (already processed or running): id=%s", analysis_id)
                return AtsOutcome(analysis_id, "skipped")
            analysis = session.get(AtsAnalysis, analysis_id)
            if analysis is None:
                return AtsOutcome(analysis_id, "skipped")
            try:
                self._compute(session, analysis)
            except AnalysisInputError as exc:
                session.rollback()
                return self._finish_failed(session, analysis_id, exc.code, exc.message, requeue=False)
            except OperationalError:
                session.rollback()
                logger.warning("ATS analysis database error: id=%s retry=%s", analysis_id, not final_attempt)
                return self._finish_failed(
                    session, analysis_id, "database_unavailable",
                    "The database was temporarily unavailable.", requeue=not final_attempt,
                )
            except Exception as exc:
                session.rollback()
                # Type and id only: the message could contain resume or job text.
                logger.error("ATS analysis failed unexpectedly: id=%s error=%s", analysis_id, type(exc).__name__)
                self._finish_failed(
                    session, analysis_id, "internal_error", "The analysis failed because of a server error.",
                    requeue=False,
                )
                raise
            return AtsOutcome(analysis_id, "succeeded")

    def _finish_failed(
        self, session: Session, analysis_id: uuid.UUID, code: str, message: str, *, requeue: bool
    ) -> AtsOutcome:
        analysis = session.get(AtsAnalysis, analysis_id)
        if analysis is not None:
            analysis.status = AtsStatus.QUEUED.value if requeue else AtsStatus.FAILED.value
            analysis.finished_at = None if requeue else self._runtime.now()
            analysis.error_code = code
            analysis.error_message = message[:500]
            session.commit()
        logger.warning("ATS analysis %s: id=%s code=%s", "requeued" if requeue else "failed", analysis_id, code)
        return AtsOutcome(analysis_id, "requeued" if requeue else "failed", code)

    # ------------------------------------------------------------------ the analysis
    def _job_description(self, session: Session, analysis: AtsAnalysis) -> tuple[str, JDRequirements, str]:
        if analysis.source_type == AtsSource.JOB.value:
            job = visible_job(session, analysis.job_id, analysis.user_id) if analysis.job_id else None
            if job is None:
                raise AnalysisInputError("job_unavailable", "The job is no longer available.")
            return job.description or "", requirements_from_job(job), job_fingerprint(job)
        text = analysis.job_description or ""
        return (
            text,
            analyze_job_description(text, title=analysis.job_title),
            custom_fingerprint(analysis.job_title, text),
        )

    def _compute(self, session: Session, analysis: AtsAnalysis) -> None:
        runtime = self._runtime
        settings = runtime.settings
        today = runtime.now().date()

        resume_input = load_resume_input(session, analysis.resume_id, analysis.user_id)
        if resume_input is None:
            raise AnalysisInputError("resume_unavailable", "The resume is no longer available.")
        check_resume_eligible(resume_input.resume)
        jd_text, jd, jd_fp = self._job_description(session, analysis)

        ai = AIOutcome()
        provider = runtime.llm_provider()
        assistant = AtsAI(provider, max_attempts=settings.llm_max_attempts, sleep=runtime.sleep) if provider else None
        if assistant is not None and provider is not None:
            ai.provider = getattr(provider, "provider_name", "unknown")[:50]
            ai.model = getattr(provider, "model", "unknown")[:200]
            if settings.ats_ai_jd_enrichment and jd_text.strip():
                jd, ai.jd_enrichment = assistant.enrich_requirements(jd_text, jd)
        if jd.is_empty:
            raise AnalysisInputError(
                "jd_no_requirements",
                "No skills, responsibilities or other requirements could be identified in this job description, "
                "so it cannot be compared with your resume.",
            )

        resume = resume_input.resume
        facts = build_resume_facts(
            resume_input.text,
            resume_input.data,
            needs_review=bool(resume_input.extraction and resume_input.extraction.needs_review),
            warning_count=len(resume_input.extraction.warnings) if resume_input.extraction else 0,
            file_type=resume.file_type,
            page_count=resume.page_count,
        )
        checks = run_structure_checks(facts, today)
        result = score_resume(jd=jd, jd_text=jd_text, facts=facts, checks=checks, today=today, config=runtime.config)
        recommendations = rule_recommendations(jd, jd_text, facts, result, checks)
        if assistant is not None and settings.ats_ai_suggestions:
            suggestions, ai.suggestions = assistant.suggest(
                facts, jd, jd_text, result, max_resume_chars=settings.ats_ai_max_resume_chars
            )
            recommendations = suggestions + recommendations

        # Replace any earlier results (a retried analysis) in the same transaction.
        analysis.components.clear()
        analysis.keywords.clear()
        analysis.checks.clear()
        analysis.recommendations.clear()
        session.flush()
        for position, name in enumerate(COMPONENTS):
            component = result.components[name]
            analysis.components.append(AtsScoreComponent(
                component=name, position=position, score=component.score, weight=component.weight,
                contribution=component.contribution, explanation=component.explanation,
            ))
        for position, item in enumerate(result.keywords):
            analysis.keywords.append(AtsKeywordResult(
                position=position, keyword=item.keyword[:100], keyword_key=key(item.keyword)[:100], kind=item.kind,
                importance=item.importance, match_type=item.match_type, credit=item.credit, sections=item.sections,
            ))
        for position, check in enumerate(checks):
            analysis.checks.append(AtsStructureCheck(
                position=position, check_id=check.id, label=check.label, status=check.status,
                message=check.message[:1000], weight=check.weight, details=check.details,
            ))
        for position, rec in enumerate(recommendations):
            analysis.recommendations.append(AtsRecommendation(
                position=position, category=rec.category, origin=rec.origin, current_content=rec.current_content,
                issue=rec.issue, suggestion=rec.suggestion, reason=rec.reason,
                related_requirement=(rec.related_requirement or None) and rec.related_requirement[:400],
                requires_verification=rec.requires_verification,
            ))

        analysis.overall_score = result.overall
        analysis.label = result.label
        analysis.data_completeness = result.data_completeness
        analysis.resume_fingerprint = resume_input.fingerprint
        analysis.jd_fingerprint = jd_fp
        analysis.scoring_version = result.scoring_version
        analysis.jd_requirements = jd.model_dump(mode="json")
        analysis.details = {
            "summary": result.summary,
            "unknown_components": result.unknown_components,
            "unknown_component_value": result.unknown_component_value,
            "keyword_basis": result.keyword_basis,
            "skills": result.skills,
            "experience": result.experience,
            "relevance": result.relevance,
            "text_only": not facts.has_extraction,
            "ai": ai.as_dict(),
        }
        analysis.ai_status = ai.status
        analysis.llm_provider = ai.provider
        analysis.llm_model = ai.model
        analysis.status = AtsStatus.SUCCEEDED.value
        analysis.finished_at = runtime.now()
        analysis.error_code = None
        analysis.error_message = None
        session.commit()
        logger.info(
            "ATS analysis finished: id=%s score=%s keywords=%s recommendations=%s ai=%s",
            analysis.id, result.overall, len(result.keywords), len(recommendations), ai.status,
        )
