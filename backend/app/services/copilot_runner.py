"""Generate one draft (the background part).

1. Claim the document atomically (queued -> running): a duplicate or redelivered
   task finds nothing to claim and does nothing.
2. Load the inputs as they are now: the verified facts from the career profile
   and the job description (the job may have been removed meanwhile).
3. Generate and validate (app.copilot.generator), then store the validated
   content, a snapshot of the facts it cites, and the fingerprints of the
   inputs actually used.

A timeout or unavailable provider, or a database error, puts the document back in
the queue for a Celery retry; on the last attempt, or for any other problem, it is
marked failed with a code and a safe message. Logs carry ids and codes only, never
facts, job text, prompts or model output.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.copilot.generator import DraftGenerator, GenerationError
from app.copilot.render import LINKEDIN_MAX_CHARS, greeting
from app.copilot.schemas import GenerationOptions
from app.models.application import Application, ApplicationDocument, DocumentStatus
from app.services.copilot_inputs import DraftInputError, load_facts_for, load_job_context
from app.services.copilot_runtime import CopilotRuntime

logger = logging.getLogger(__name__)

RETRYABLE_CODES = frozenset({"llm_timeout", "llm_unavailable"})
ERROR_MESSAGES = {
    "llm_not_configured": "AI drafting is not configured on this server.",
    "llm_timeout": "The AI service did not answer in time.",
    "llm_unavailable": "The AI service is unavailable.",
    "llm_invalid_output": "The AI service returned an unusable answer.",
    "llm_ungrounded": "The AI kept writing statements your profile does not support, so the draft was discarded.",
    "database_unavailable": "The database was temporarily unavailable.",
    "internal_error": "The draft failed because of a server error.",
    "profile_empty": "Your career profile has no experience, skills or education to write from yet.",
}


@dataclass(frozen=True)
class CopilotOutcome:
    document_id: uuid.UUID
    status: str  # succeeded | failed | requeued | skipped
    error_code: str | None = None


def stale_after(runtime: CopilotRuntime) -> timedelta:
    """How long a draft may stay queued or running before it is considered abandoned."""
    settings = runtime.settings
    per_attempt = settings.copilot_task_time_limit_seconds + 120
    return timedelta(seconds=per_attempt * (settings.copilot_task_max_retries + 1) + 600)


def linkedin_budget(options: GenerationOptions, candidate_name: str | None) -> int:
    """Characters left for the message body once the greeting and signature are added."""
    return LINKEDIN_MAX_CHARS - len(greeting("outreach_linkedin", options.recipient_name)) \
        - len(candidate_name or "[Your name]") - 2


class CopilotRunner:
    def __init__(self, runtime: CopilotRuntime) -> None:
        self._runtime = runtime

    def process(self, document_id: uuid.UUID, *, final_attempt: bool = True) -> CopilotOutcome:
        with self._runtime.session_factory() as session:
            claimed = session.execute(
                update(ApplicationDocument)
                .where(ApplicationDocument.id == document_id, ApplicationDocument.status == DocumentStatus.QUEUED.value)
                .values(status=DocumentStatus.RUNNING.value, started_at=self._runtime.now(),
                        attempts=ApplicationDocument.attempts + 1, updated_at=self._runtime.now())
                .execution_options(synchronize_session=False)
            )
            session.commit()
            if claimed.rowcount != 1:
                logger.info("Draft not claimable (already processed or running): id=%s", document_id)
                return CopilotOutcome(document_id, "skipped")
            document = session.get(ApplicationDocument, document_id)
            if document is None:
                return CopilotOutcome(document_id, "skipped")
            try:
                self._generate(session, document)
            except DraftInputError as exc:
                session.rollback()
                return self._finish_failed(session, document_id, exc.code, exc.message, requeue=False)
            except GenerationError as exc:
                session.rollback()
                requeue = exc.code in RETRYABLE_CODES and not final_attempt
                return self._finish_failed(session, document_id, exc.code, ERROR_MESSAGES.get(exc.code, exc.code),
                                           requeue=requeue)
            except OperationalError:
                session.rollback()
                logger.warning("Draft database error: id=%s retry=%s", document_id, not final_attempt)
                return self._finish_failed(session, document_id, "database_unavailable",
                                           ERROR_MESSAGES["database_unavailable"], requeue=not final_attempt)
            except Exception as exc:
                session.rollback()
                # Type and id only: the message could contain profile or job text.
                logger.error("Draft failed unexpectedly: id=%s error=%s", document_id, type(exc).__name__)
                self._finish_failed(session, document_id, "internal_error", ERROR_MESSAGES["internal_error"],
                                    requeue=False)
                raise
            return CopilotOutcome(document_id, "succeeded")

    def _finish_failed(self, session: Session, document_id: uuid.UUID, code: str, message: str, *,
                       requeue: bool) -> CopilotOutcome:
        document = session.get(ApplicationDocument, document_id)
        if document is not None:
            document.status = DocumentStatus.QUEUED.value if requeue else DocumentStatus.FAILED.value
            document.finished_at = None if requeue else self._runtime.now()
            document.error_code = code
            document.error_message = message[:500]
            document.updated_at = self._runtime.now()
            session.commit()
        logger.warning("Draft %s: id=%s code=%s", "requeued" if requeue else "failed", document_id, code)
        return CopilotOutcome(document_id, "requeued" if requeue else "failed", code)

    def _generate(self, session: Session, document: ApplicationDocument) -> None:
        settings = self._runtime.settings
        application = session.get(Application, document.application_id)
        if application is None:
            raise DraftInputError("application_missing", "The application no longer exists.")
        job = load_job_context(session, application)
        facts = load_facts_for(session, document.user_id, settings.copilot_max_fact_chars)
        if facts.is_empty:
            raise DraftInputError("profile_empty", ERROR_MESSAGES["profile_empty"])
        options = GenerationOptions.model_validate(document.options or {})
        provider = self._runtime.llm_provider()
        generator = DraftGenerator(provider, max_attempts=settings.llm_max_attempts, sleep=self._runtime.sleep,
                                   max_jd_chars=settings.copilot_max_jd_chars)
        draft = generator.generate(document.kind, facts, job, options,
                                   linkedin_budget=linkedin_budget(options, facts.full_name))

        cited: dict[str, str] = {}
        for fact_id in _cited_ids(draft.content):
            fact = facts.get(fact_id)
            if fact is not None:
                cited[fact_id] = fact.text
        document.content = draft.content | {
            "facts": cited,
            "basis": {"source_resume": facts.source_resume, "review_required": facts.review_required},
        }
        document.validation = draft.validation
        document.method = draft.method
        document.facts_fingerprint = facts.fingerprint
        document.jd_fingerprint = job.fingerprint
        document.llm_provider = getattr(provider, "provider_name", None) if draft.method == "ai" else None
        document.llm_model = getattr(provider, "model", None) if draft.method == "ai" else None
        document.status = DocumentStatus.SUCCEEDED.value
        document.error_code = None
        document.error_message = None
        document.finished_at = self._runtime.now()
        document.updated_at = self._runtime.now()
        session.commit()
        logger.info("Draft generated: id=%s kind=%s method=%s accepted=%s rejected=%s", document.id, document.kind,
                    draft.method, draft.validation.get("accepted"), draft.validation.get("rejected"))


def _cited_ids(content: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    items: list[dict[str, Any]] = [s for paragraph in content.get("paragraphs", []) for s in paragraph]
    items += content.get("sentences", [])
    items += [p for question in content.get("questions", []) for p in question.get("answer_points", [])]
    for item in items:
        ids.extend(item.get("fact_ids", []))
    return list(dict.fromkeys(ids))
