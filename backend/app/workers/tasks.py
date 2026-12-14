"""Background task definitions."""

import logging
import uuid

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
