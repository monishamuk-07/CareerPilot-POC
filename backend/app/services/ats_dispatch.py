"""Hand an ATS analysis to the background: Celery, or inline for local development without Redis."""

import logging
import uuid

from fastapi import BackgroundTasks

from app.models.ats_analysis import AtsAnalysis, AtsStatus
from app.services.ats_runner import AtsRunner
from app.services.ats_runtime import AtsRuntime

logger = logging.getLogger(__name__)


class AtsQueueUnavailableError(Exception):
    pass


def run_inline(runtime: AtsRuntime, analysis_id: uuid.UUID) -> None:
    try:
        AtsRunner(runtime).process(analysis_id, final_attempt=True)
    except Exception as exc:  # noqa: BLE001 - background work must not crash the server; the analysis is marked failed
        logger.error("Inline ATS analysis failed: id=%s error=%s", analysis_id, type(exc).__name__)


def dispatch_analysis(runtime: AtsRuntime, analysis_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
    if runtime.settings.ats_processing_mode == "inline":
        background_tasks.add_task(run_inline, runtime, analysis_id)
        return
    from app.workers.tasks import analyze_resume_ats_task

    try:
        analyze_resume_ats_task.apply_async(kwargs={"analysis_id": str(analysis_id)}, retry=False)
    except Exception as exc:  # noqa: BLE001 - broker errors vary by transport
        logger.error("ATS analysis could not be queued: id=%s error=%s", analysis_id, type(exc).__name__)
        with runtime.session_factory() as session:
            analysis = session.get(AtsAnalysis, analysis_id)
            if analysis is not None and analysis.status == AtsStatus.QUEUED.value:
                analysis.status = AtsStatus.FAILED.value
                analysis.finished_at = runtime.now()
                analysis.error_code = "queue_unavailable"
                analysis.error_message = "The background worker queue is unavailable."
                session.commit()
        raise AtsQueueUnavailableError from None
