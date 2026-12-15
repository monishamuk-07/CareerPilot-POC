"""Hand a draft to the background: Celery, or inline for local development without Redis."""

import logging
import uuid

from fastapi import BackgroundTasks

from app.models.application import ApplicationDocument, DocumentStatus
from app.services.copilot_runner import CopilotRunner
from app.services.copilot_runtime import CopilotRuntime

logger = logging.getLogger(__name__)


class CopilotQueueUnavailableError(Exception):
    pass


def run_inline(runtime: CopilotRuntime, document_id: uuid.UUID) -> None:
    try:
        CopilotRunner(runtime).process(document_id, final_attempt=True)
    except Exception as exc:  # noqa: BLE001 - background work must not crash the server; the draft is marked failed
        logger.error("Inline draft generation failed: id=%s error=%s", document_id, type(exc).__name__)


def dispatch_document(runtime: CopilotRuntime, document_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
    if runtime.settings.copilot_processing_mode == "inline":
        background_tasks.add_task(run_inline, runtime, document_id)
        return
    from app.workers.tasks import generate_application_document_task

    try:
        generate_application_document_task.apply_async(kwargs={"document_id": str(document_id)}, retry=False)
    except Exception as exc:  # noqa: BLE001 - broker errors vary by transport
        logger.error("Draft could not be queued: id=%s error=%s", document_id, type(exc).__name__)
        with runtime.session_factory() as session:
            document = session.get(ApplicationDocument, document_id)
            if document is not None and document.status == DocumentStatus.QUEUED.value:
                document.status = DocumentStatus.FAILED.value
                document.finished_at = runtime.now()
                document.error_code = "queue_unavailable"
                document.error_message = "The background worker queue is unavailable."
                session.commit()
        raise CopilotQueueUnavailableError from None
