"""Background task definitions."""

import logging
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
    retry_sources = [outcome.source for outcome in outcomes if outcome.retryable]
    if retry_sources and self.request.retries < self.max_retries:
        countdown = 60 * 2**self.request.retries
        logger.info("Retrying job ingestion: sources=%s countdown=%s", retry_sources, countdown)
        raise self.retry(
            kwargs={"sources": retry_sources, "trigger": trigger, "requested_by": requested_by},
            countdown=countdown,
        )
    return {outcome.source: outcome.status for outcome in outcomes}
