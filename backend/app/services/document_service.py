"""Drafts of an application: request (a new version), read, edit, retry, delete, export.

Every query is scoped to the current user through the application. Generation
itself runs in the background (app.services.copilot_runner). Reading a draft
fills in the candidate's current name and the recipient's name on the server,
and reports whether the profile or the job changed since it was written.
"""

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.copilot.facts import CandidateFacts
from app.copilot.render import render_text
from app.copilot.schemas import GenerationOptions
from app.matching.skills import canonical_skills
from app.models.application import (
    ACTIVE_DOCUMENT_STATUSES,
    Application,
    ApplicationDocument,
    DocumentStatus,
)
from app.models.user import User
from app.schemas.application_document import (
    DocumentEdit,
    DocumentRead,
    DocumentRequest,
    DocumentSummary,
)
from app.services.application_service import ApplicationNotFoundError
from app.services.copilot_inputs import DraftInputError, jd_fingerprint, load_facts, load_job_context
from app.services.copilot_runner import stale_after
from app.services.copilot_runtime import CopilotRuntime

logger = logging.getLogger(__name__)


class DocumentNotFoundError(Exception):
    pass


class DocumentBusyError(Exception):
    pass


class DocumentNotRetryableError(Exception):
    pass


class DocumentNotReadyError(Exception):
    pass


class TooManyActiveDraftsError(Exception):
    pass


class InvalidDraftRequest(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DocumentService:
    def __init__(self, db: Session, runtime: CopilotRuntime) -> None:
        self._db = db
        self._runtime = runtime
        self._now = runtime.now()
        self._facts: CandidateFacts | None = None

    def now(self) -> datetime:
        return self._now

    # ------------------------------------------------------------------ lookups
    def _application(self, user: User, application_id: uuid.UUID) -> Application:
        application = self._db.scalar(
            select(Application).where(Application.id == application_id, Application.user_id == user.id)
        )
        if application is None:
            raise ApplicationNotFoundError
        return application

    def _document(self, user: User, application_id: uuid.UUID, document_id: uuid.UUID) -> ApplicationDocument:
        self._application(user, application_id)
        document = self._db.scalar(select(ApplicationDocument).where(
            ApplicationDocument.id == document_id, ApplicationDocument.application_id == application_id,
            ApplicationDocument.user_id == user.id,
        ))
        if document is None:
            raise DocumentNotFoundError
        return document

    def _current_facts(self, user: User) -> CandidateFacts:
        if self._facts is None:
            self._facts = load_facts(self._db, user, self._runtime.settings.copilot_max_fact_chars)
        return self._facts

    # ------------------------------------------------------------------ requesting
    def request(self, user: User, application_id: uuid.UUID, payload: DocumentRequest) -> tuple[ApplicationDocument, bool]:
        """Queue a new version. Returns ``(document, created)``; a draft of this kind already running is reused."""
        application = self._application(user, application_id)
        job = load_job_context(self._db, application)  # refuses early when the job can no longer be used
        facts = self._current_facts(user)
        if facts.is_empty:
            raise DraftInputError("profile_empty", "Your career profile has no experience, skills or education to "
                                                   "write from yet. Upload a resume or complete your profile first.")
        options = self._check_options(payload.options, facts)

        active = self._active(application.id, payload.kind)
        if active is not None:
            return active, False
        running = self._db.scalar(select(func.count()).select_from(ApplicationDocument).where(
            ApplicationDocument.user_id == user.id, ApplicationDocument.status.in_(ACTIVE_DOCUMENT_STATUSES)
        )) or 0
        if running >= self._runtime.settings.copilot_max_active_per_user:
            raise TooManyActiveDraftsError

        version = (self._db.scalar(select(func.max(ApplicationDocument.version)).where(
            ApplicationDocument.application_id == application.id, ApplicationDocument.kind == payload.kind
        )) or 0) + 1
        document = ApplicationDocument(
            application_id=application.id, user_id=user.id, kind=payload.kind, version=version,
            status=DocumentStatus.QUEUED.value, options=options.model_dump(),
            facts_fingerprint=facts.fingerprint, jd_fingerprint=job.fingerprint,
        )
        self._db.add(document)
        try:
            self._db.flush()
        except IntegrityError:  # requested concurrently
            self._db.rollback()
            active = self._active(application.id, payload.kind)
            if active is None:
                raise
            return active, False
        self._prune(application.id, payload.kind)
        self._db.commit()
        logger.info("Draft requested: user_id=%s document_id=%s kind=%s version=%s",
                    user.id, document.id, document.kind, document.version)
        return document, True

    def _check_options(self, options: GenerationOptions, facts: CandidateFacts) -> GenerationOptions:
        """Focus skills must be skills the profile shows; they are sent as canonical names only."""
        available = facts.skills
        names: list[str] = []
        for item in options.focus_skills:
            canonical = [name for name in canonical_skills(item) if name in available]
            if not canonical:
                raise InvalidDraftRequest(f"“{item[:60]}” is not a skill in your profile, so it cannot be emphasised.")
            names.extend(canonical)
        recipient = " ".join((options.recipient_name or "").split()) or None
        return options.model_copy(update={"focus_skills": list(dict.fromkeys(names))[:5], "recipient_name": recipient})

    def _active(self, application_id: uuid.UUID, kind: str) -> ApplicationDocument | None:
        return self._db.scalar(select(ApplicationDocument).where(
            ApplicationDocument.application_id == application_id, ApplicationDocument.kind == kind,
            ApplicationDocument.status.in_(ACTIVE_DOCUMENT_STATUSES),
        ))

    def _prune(self, application_id: uuid.UUID, kind: str) -> None:
        """Keep the newest versions per kind; never delete one that is being generated."""
        keep = self._runtime.settings.copilot_max_versions_per_kind
        rows = list(self._db.scalars(
            select(ApplicationDocument).where(ApplicationDocument.application_id == application_id,
                                              ApplicationDocument.kind == kind)
            .order_by(ApplicationDocument.version.desc())
        ))
        for row in rows[keep:]:
            if row.status not in ACTIVE_DOCUMENT_STATUSES:
                self._db.delete(row)

    # ------------------------------------------------------------------ changes
    def retry(self, user: User, application_id: uuid.UUID, document_id: uuid.UUID) -> ApplicationDocument:
        document = self._document(user, application_id, document_id)
        stalled = self._is_stalled(document)
        if document.status != DocumentStatus.FAILED.value and not stalled:
            raise DocumentNotRetryableError
        if not stalled and self._active(application_id, document.kind) is not None:
            raise DocumentBusyError
        document.status = DocumentStatus.QUEUED.value
        document.error_code = None
        document.error_message = None
        document.started_at = None
        document.finished_at = None
        document.updated_at = self._now
        self._db.commit()
        logger.info("Draft retry requested: user_id=%s document_id=%s", user.id, document.id)
        return document

    def edit(self, user: User, application_id: uuid.UUID, document_id: uuid.UUID,
             payload: DocumentEdit) -> ApplicationDocument:
        document = self._document(user, application_id, document_id)
        if document.status != DocumentStatus.SUCCEEDED.value:
            raise DocumentNotReadyError
        document.edited_text = payload.edited_text
        document.edited_at = self._now if payload.edited_text is not None else None
        document.updated_at = self._now
        self._db.commit()
        logger.info("Draft edited: user_id=%s document_id=%s reset=%s", user.id, document.id,
                    payload.edited_text is None)
        return document

    def delete(self, user: User, application_id: uuid.UUID, document_id: uuid.UUID) -> None:
        document = self._document(user, application_id, document_id)
        if document.status in ACTIVE_DOCUMENT_STATUSES and not self._is_stalled(document):
            raise DocumentBusyError
        self._db.delete(document)
        self._db.commit()
        logger.info("Draft deleted: user_id=%s document_id=%s", user.id, document_id)

    # ------------------------------------------------------------------ reading
    def _is_stalled(self, document: ApplicationDocument) -> bool:
        if document.status not in ACTIVE_DOCUMENT_STATUSES:
            return False
        since = document.started_at or document.created_at
        return since is not None and self._now - since > stale_after(self._runtime)

    def _stale_reasons(self, user: User, application: Application, document: ApplicationDocument) -> list[str]:
        if document.status != DocumentStatus.SUCCEEDED.value:
            return []
        reasons = []
        if self._current_facts(user).fingerprint != document.facts_fingerprint:
            reasons.append("profile_changed")
        current_job = jd_fingerprint(self._db, application)
        if current_job is None:
            reasons.append("job_removed")
        elif current_job != document.jd_fingerprint:
            reasons.append("job_changed")
        return reasons

    def _summary_values(self, user: User, application: Application, document: ApplicationDocument) -> dict[str, Any]:
        stalled = self._is_stalled(document)
        reasons = self._stale_reasons(user, application, document)
        return {
            "id": document.id, "application_id": document.application_id, "kind": document.kind,
            "version": document.version, "status": document.status, "method": document.method,
            "is_edited": document.edited_text is not None, "is_stale": bool(reasons), "stale_reasons": reasons,
            "is_stalled": stalled, "can_retry": document.status == DocumentStatus.FAILED.value or stalled,
            "error_code": document.error_code, "error_message": document.error_message,
            "attempts": document.attempts, "created_at": document.created_at, "started_at": document.started_at,
            "finished_at": document.finished_at,
        }

    def list_documents(self, user: User, application_id: uuid.UUID, kind: str | None) -> list[DocumentSummary]:
        application = self._application(user, application_id)
        conditions = [ApplicationDocument.application_id == application.id, ApplicationDocument.user_id == user.id]
        if kind is not None:
            conditions.append(ApplicationDocument.kind == kind)
        rows = self._db.scalars(select(ApplicationDocument).where(*conditions)
                                .order_by(ApplicationDocument.created_at.desc(), ApplicationDocument.version.desc()))
        return [DocumentSummary(**self._summary_values(user, application, row)) for row in rows]

    def read(self, user: User, application_id: uuid.UUID, document_id: uuid.UUID) -> DocumentRead:
        return self.read_of(user, self._document(user, application_id, document_id))

    def read_of(self, user: User, document: ApplicationDocument) -> DocumentRead:
        application = self._application(user, document.application_id)
        options = GenerationOptions.model_validate(document.options or {})
        content = dict(document.content) if document.content else None
        facts: dict[str, str] = content.pop("facts", {}) if content else {}
        basis: dict[str, Any] = content.pop("basis", {}) if content else {}
        generated = None
        if content is not None and document.status == DocumentStatus.SUCCEEDED.value:
            generated = render_text(document.kind, content, candidate_name=self._current_facts(user).full_name,
                                    recipient_name=options.recipient_name, job_title=application.job_title)
        validation = document.validation or None
        return DocumentRead(
            **self._summary_values(user, application, document),
            options=options, content=content, facts=facts, generated_text=generated,
            edited_text=document.edited_text, text=document.edited_text if document.edited_text is not None else generated,
            validation=validation, needs_input=bool(validation and validation.get("needs_input")),
            source_resume=basis.get("source_resume"), review_required=bool(basis.get("review_required")),
            llm_model=document.llm_model, edited_at=document.edited_at,
        )

    def export_text(self, user: User, application_id: uuid.UUID, document_id: uuid.UUID) -> tuple[DocumentRead, str]:
        detail = self.read(user, application_id, document_id)
        if detail.status != DocumentStatus.SUCCEEDED.value or detail.text is None:
            raise DocumentNotReadyError
        return detail, detail.text
