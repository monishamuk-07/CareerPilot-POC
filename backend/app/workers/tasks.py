"""Background task definitions."""

import logging
import os
import traceback
import uuid
from typing import Any

from app.core.config import get_settings
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_time_limit = get_settings().resume_task_time_limit_seconds


@celery_app.task(name="careerpilot.ping")
def ping() -> str:
    """Round-trip task used to confirm the worker can consume jobs."""
    return "pong"


@celery_app.task(
    name="careerpilot.resumes.process",
    # Late acknowledgement: a task lost to a worker crash is redelivered. The pipeline's
    # atomic claim makes redelivered or duplicate tasks harmless no-ops.
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    soft_time_limit=_time_limit,
    time_limit=_time_limit + 30,
)
def process_resume_task(resume_id: str) -> str:
    """Process one uploaded resume. The argument is an id only, never file contents."""
    # Imported here so the worker process builds its runtime lazily, after settings load.
    from app.services.resume_processing import ResumeProcessor
    from app.services.resume_runtime import get_resume_runtime

    try:
        parsed = uuid.UUID(resume_id)
    except ValueError:
        logger.error("Resume task received an invalid id")
        return "invalid"
    return ResumeProcessor(get_resume_runtime()).process(parsed)


_settings = get_settings()


@celery_app.task(
    name="careerpilot.jobs.ingest",
    bind=True,
    acks_late=True,
    ignore_result=True,
    max_retries=_settings.job_ingest_task_max_retries,
    soft_time_limit=_settings.job_ingest_time_limit_seconds,
    time_limit=_settings.job_ingest_time_limit_seconds + 60,
)
def ingest_jobs_task(
    self: Any,
    sources: list[str] | None = None,
    trigger: str = "scheduled",
    requested_by: str | None = None,
) -> dict[str, str]:
    """Fetch jobs from the configured providers.

    Providers that failed only for temporary reasons (timeouts, 5xx, rate limits)
    are retried later with exponential back-off; the others are not.
    """
    from app.models.job_ingestion_run import RunTrigger
    from app.services.job_ingestion import run_job_ingestion

    try:
        run_trigger = RunTrigger(trigger)
    except ValueError:
        run_trigger = RunTrigger.SCHEDULED
    try:
        user_id = uuid.UUID(requested_by) if requested_by else None
    except ValueError:
        user_id = None

    outcomes = run_job_ingestion(sources, run_trigger, user_id)
    _queue_job_embeddings(outcomes)
    retry_sources = [outcome.source for outcome in outcomes if outcome.retryable]
    if retry_sources and self.request.retries < self.max_retries:
        countdown = 60 * 2**self.request.retries
        logger.info("Retrying job ingestion: sources=%s countdown=%s", retry_sources, countdown)
        raise self.retry(
            kwargs={"sources": retry_sources, "trigger": trigger, "requested_by": requested_by},
            countdown=countdown,
        )
    return {outcome.source: outcome.status for outcome in outcomes}


def _queue_job_embeddings(outcomes: list[Any]) -> None:
    """After new or changed jobs were stored, embed them in the background so matching is ready."""
    changed = sum(outcome.stats.get("created", 0) + outcome.stats.get("updated", 0) for outcome in outcomes)
    if not changed or _settings.embedding_provider == "disabled":
        return
    try:
        embed_jobs_task.apply_async(retry=False)
    except Exception as exc:  # noqa: BLE001 - matching refreshes embed jobs too, so this is not fatal
        logger.warning("Job embedding task could not be queued: error=%s", type(exc).__name__)


# --------------------------------------------------------------------------- job matching (Phase 5)
@celery_app.task(
    name="careerpilot.matches.refresh",
    bind=True,
    # A redelivered or duplicate task is harmless: the run is claimed atomically (queued -> running).
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    max_retries=_settings.match_task_max_retries,
    soft_time_limit=_settings.match_task_time_limit_seconds,
    time_limit=_settings.match_task_time_limit_seconds + 60,
)
def refresh_matches_task(self: Any, run_id: str) -> str:
    """Recalculate one user's matches. The argument is a run id only, never profile data."""
    from app.services.match_runtime import get_match_runtime
    from app.services.matching_service import MatchRunner

    try:
        parsed = uuid.UUID(run_id)
    except ValueError:
        logger.error("Match refresh task received an invalid id")
        return "invalid"
    final_attempt = self.request.retries >= self.max_retries
    outcome = MatchRunner(get_match_runtime()).process(parsed, final_attempt=final_attempt)
    if outcome.status == "requeued":
        countdown = 60 * 2**self.request.retries
        logger.info("Retrying match refresh: run_id=%s code=%s countdown=%s", run_id, outcome.error_code, countdown)
        raise self.retry(kwargs={"run_id": run_id}, countdown=countdown)
    return outcome.status


@celery_app.task(
    name="careerpilot.matches.embed_jobs",
    bind=True,
    acks_late=True,
    ignore_result=True,
    max_retries=_settings.match_task_max_retries,
    soft_time_limit=_settings.match_task_time_limit_seconds,
    time_limit=_settings.match_task_time_limit_seconds + 60,
)
def embed_jobs_task(self: Any) -> dict[str, int]:
    """Embed every listed job whose embedding is missing or out of date (idempotent)."""
    from app.rag.embeddings import EmbeddingError
    from app.services.embedding_service import EmbeddingService
    from app.services.job_service import JobService
    from app.services.match_runtime import get_match_runtime

    runtime = get_match_runtime()
    with runtime.session_factory() as session:
        try:
            stats = EmbeddingService(session, runtime.provider()).ensure_job_embeddings(
                [JobService(session, now=runtime.now()).listed_condition()]
            )
        except EmbeddingError as exc:
            session.rollback()
            if exc.retryable and self.request.retries < self.max_retries:
                raise self.retry(countdown=60 * 2**self.request.retries) from None
            logger.error("Job embedding failed: code=%s", exc.code)
            return {"checked": 0, "embedded": 0}
    return {"checked": stats.checked, "embedded": stats.embedded}


@celery_app.task(name="careerpilot.matches.refresh_stale", ignore_result=True)
def refresh_stale_matches_task(limit: int = 200) -> int:
    """Queue refreshes for users whose matches are older than a job or profile change."""
    from app.models.job_match import MatchRunTrigger
    from app.models.user import User
    from app.services.match_runtime import get_match_runtime
    from app.services.matching_service import ProfileNotReadyError, request_refresh, users_needing_refresh

    runtime = get_match_runtime()
    queued = 0
    with runtime.session_factory() as session:
        for user_id in users_needing_refresh(session, limit):
            user = session.get(User, user_id)
            if user is None or not user.is_active:
                continue
            try:
                run, created = request_refresh(session, runtime, user, MatchRunTrigger.SCHEDULED)
            except ProfileNotReadyError:
                continue
            if created:
                refresh_matches_task.apply_async(kwargs={"run_id": str(run.id)}, retry=False)
                queued += 1
    if queued:
        logger.info("Scheduled match refreshes queued: count=%s", queued)
    return queued


# --------------------------------------------------------------------------- ATS resume analyzer (Phase 6)
@celery_app.task(
    name="careerpilot.ats.analyze",
    bind=True,
    # A redelivered or duplicate task is harmless: the analysis is claimed atomically (queued -> running).
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    max_retries=_settings.ats_task_max_retries,
    soft_time_limit=_settings.ats_task_time_limit_seconds,
    time_limit=_settings.ats_task_time_limit_seconds + 30,
)
def analyze_resume_ats_task(self: Any, analysis_id: str) -> str:
    """Run one ATS analysis. The argument is an analysis id only, never resume or job text."""
    from app.services.ats_runner import AtsRunner
    from app.services.ats_runtime import get_ats_runtime

    try:
        parsed = uuid.UUID(analysis_id)
    except ValueError:
        logger.error("ATS analysis task received an invalid id")
        return "invalid"
    final_attempt = self.request.retries >= self.max_retries
    try:
        outcome = AtsRunner(get_ats_runtime()).process(parsed, final_attempt=final_attempt)
    except Exception as exc:
        # The runner has already recorded the failure. Not re-raised: Celery would log the exception's
        # message, which can contain resume or job text. Log the type and location only.
        frame = traceback.extract_tb(exc.__traceback__)[-1] if exc.__traceback__ else None
        where = f"{os.path.basename(frame.filename)}:{frame.lineno}" if frame else "unknown"
        logger.error("ATS analysis task failed: id=%s error=%s at=%s", analysis_id, type(exc).__name__, where)
        return "failed"
    if outcome.status == "requeued":
        countdown = 30 * 2**self.request.retries
        logger.info("Retrying ATS analysis: id=%s code=%s countdown=%s", analysis_id, outcome.error_code, countdown)
        raise self.retry(kwargs={"analysis_id": analysis_id}, countdown=countdown)
    return outcome.status


# --------------------------------------------------------------------------- application copilot (Phase 7)
@celery_app.task(
    name="careerpilot.copilot.generate",
    bind=True,
    # A redelivered or duplicate task is harmless: the document is claimed atomically (queued -> running).
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    max_retries=_settings.copilot_task_max_retries,
    soft_time_limit=_settings.copilot_task_time_limit_seconds,
    time_limit=_settings.copilot_task_time_limit_seconds + 30,
)
def generate_application_document_task(self: Any, document_id: str) -> str:
    """Generate one draft. The argument is a document id only, never profile, job or draft text."""
    from app.services.copilot_runner import CopilotRunner
    from app.services.copilot_runtime import get_copilot_runtime

    try:
        parsed = uuid.UUID(document_id)
    except ValueError:
        logger.error("Draft task received an invalid id")
        return "invalid"
    final_attempt = self.request.retries >= self.max_retries
    try:
        outcome = CopilotRunner(get_copilot_runtime()).process(parsed, final_attempt=final_attempt)
    except Exception as exc:
        # The runner has already recorded the failure. Not re-raised: Celery would log the exception's
        # message, which can contain profile or job text. Log the type and location only.
        frame = traceback.extract_tb(exc.__traceback__)[-1] if exc.__traceback__ else None
        where = f"{os.path.basename(frame.filename)}:{frame.lineno}" if frame else "unknown"
        logger.error("Draft task failed: id=%s error=%s at=%s", document_id, type(exc).__name__, where)
        return "failed"
    if outcome.status == "requeued":
        countdown = 30 * 2**self.request.retries
        logger.info("Retrying draft: id=%s code=%s countdown=%s", document_id, outcome.error_code, countdown)
        raise self.retry(kwargs={"document_id": document_id}, countdown=countdown)
    return outcome.status
