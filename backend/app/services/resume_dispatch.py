"""Hand a stored resume to background processing.

* ``celery`` mode: publish a task for the worker. If the broker is down the
  resume is marked failed (retryable) instead of hanging in "uploaded".
* ``inline`` mode: run after the HTTP response is sent, inside the API process.
  Meant for local development without Redis.
"""

import logging
import uuid
from datetime import UTC, datetime

from fastapi import BackgroundTasks

from app.models.resume import Resume, ResumeStatus
from app.services.resume_errors import message_for
from app.services.resume_processing import ResumeProcessor
from app.services.resume_runtime import ResumeRuntime

logger = logging.getLogger(__name__)


def run_resume_processing(runtime: ResumeRuntime, resume_id: uuid.UUID) -> None:
    ResumeProcessor(runtime).process(resume_id)


def dispatch_resume_processing(
    runtime: ResumeRuntime, resume_id: uuid.UUID, background_tasks: BackgroundTasks
) -> None:
    if runtime.settings.resume_processing_mode == "inline":
        background_tasks.add_task(run_resume_processing, runtime, resume_id)
        return

    try:
        from app.workers.tasks import process_resume_task

        process_resume_task.apply_async(args=[str(resume_id)], retry=False)
    except Exception as exc:  # broker unreachable, misconfigured, ...
        logger.error("Could not queue resume processing: resume_id=%s error=%s", resume_id, type(exc).__name__)
        _mark_queue_failure(runtime, resume_id)


def _mark_queue_failure(runtime: ResumeRuntime, resume_id: uuid.UUID) -> None:
    with runtime.session_factory() as db:
        resume = db.get(Resume, resume_id)
        if resume is None or resume.processing_status != ResumeStatus.UPLOADED.value:
            return
        resume.processing_status = ResumeStatus.FAILED.value
        resume.error_code = "queue_unavailable"
        resume.extraction_error = message_for("queue_unavailable")
        resume.processed_at = datetime.now(UTC)
        db.commit()
