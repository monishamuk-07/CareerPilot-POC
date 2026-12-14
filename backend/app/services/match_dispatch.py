"""Hand a match refresh to the background: Celery, or inline for local development."""

import logging
import uuid

from fastapi import BackgroundTasks

from app.models.job_match import MatchRun, MatchRunStatus
from app.services.match_runtime import MatchRuntime
from app.services.matching_service import MatchRunner

logger = logging.getLogger(__name__)


class MatchQueueUnavailableError(Exception):
    pass


def run_inline(runtime: MatchRuntime, run_id: uuid.UUID) -> None:
    try:
        MatchRunner(runtime).process(run_id, final_attempt=True)
    except Exception as exc:  # noqa: BLE001 - background work must not crash the server; the run is marked failed
        logger.error("Inline match refresh failed: run_id=%s error=%s", run_id, type(exc).__name__)


def dispatch_refresh(runtime: MatchRuntime, run_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
    if runtime.settings.match_processing_mode == "inline":
        background_tasks.add_task(run_inline, runtime, run_id)
        return
    from app.workers.tasks import refresh_matches_task

    try:
        refresh_matches_task.apply_async(kwargs={"run_id": str(run_id)}, retry=False)
    except Exception as exc:  # noqa: BLE001 - broker errors vary by transport
        logger.error("Match refresh could not be queued: run_id=%s error=%s", run_id, type(exc).__name__)
        with runtime.session_factory() as session:
            run = session.get(MatchRun, run_id)
            if run is not None and run.status == MatchRunStatus.QUEUED.value:
                run.status = MatchRunStatus.FAILED.value
                run.finished_at = runtime.now()
                run.error_code = "queue_unavailable"
                run.error_message = "The background worker queue is unavailable."
                session.commit()
        raise MatchQueueUnavailableError from None
