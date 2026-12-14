"""Start an ingestion run in the background: through Celery, or inline for local development."""

import logging
import uuid

from fastapi import BackgroundTasks

from app.models.job_ingestion_run import RunTrigger
from app.services.job_ingestion import JobIngestionService
from app.services.job_runtime import JobRuntime

logger = logging.getLogger(__name__)


class IngestionQueueUnavailableError(Exception):
    pass


def _run_inline(runtime: JobRuntime, sources: list[str], requested_by: uuid.UUID | None) -> None:
    service = JobIngestionService(runtime.session_factory, runtime.settings, runtime.providers())
    try:
        service.run(sources, RunTrigger.MANUAL, requested_by)
    except Exception as exc:  # noqa: BLE001 - background work must not crash the server
        logger.error("Inline job ingestion failed: error=%s", type(exc).__name__)


def dispatch_ingestion(
    runtime: JobRuntime,
    sources: list[str],
    requested_by: uuid.UUID | None,
    background_tasks: BackgroundTasks,
) -> None:
    if runtime.settings.job_ingestion_mode == "inline":
        background_tasks.add_task(_run_inline, runtime, sources, requested_by)
        return
    from app.workers.tasks import ingest_jobs_task

    try:
        ingest_jobs_task.apply_async(
            kwargs={
                "sources": sources,
                "trigger": RunTrigger.MANUAL.value,
                "requested_by": str(requested_by) if requested_by else None,
            },
            retry=False,
        )
    except Exception as exc:  # noqa: BLE001 - broker errors vary by transport
        logger.error("Job ingestion could not be queued: error=%s", type(exc).__name__)
        raise IngestionQueueUnavailableError from None
