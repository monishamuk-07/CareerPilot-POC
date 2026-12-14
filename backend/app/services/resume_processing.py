"""The resume processing pipeline (runs in the Celery worker or inline).

    claim → read file → extract text → clean → AI extraction → validate/ground
    → save extraction → update profile source → final status

Guarantees:

* Idempotent: a resume is claimed atomically, so duplicate or redelivered
  tasks do nothing, and the extraction row is unique per resume (re-runs update
  it instead of inserting a second one).
* Failures never lose the upload: the stored file and resume row remain, the
  status becomes ``failed`` with a safe message, and retryable failures can be
  re-queued.
* No resume text or personal data is logged: only ids, codes, and counts.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.resume import Resume, ResumeStatus
from app.models.resume_extraction import ResumeExtraction
from app.parsers.docx_extractor import extract_docx_text
from app.parsers.pdf_extractor import extract_pdf_text
from app.parsers.text_cleaning import clean_text
from app.parsers.types import (
    MIN_MEANINGFUL_CHARS,
    ExtractedDocument,
    ExtractionStatus,
    TextExtractionError,
    meaningful_char_count,
)
from app.repositories.resume_repository import ResumeRepository
from app.schemas.resume_extraction import EXTRACTION_SCHEMA_VERSION
from app.services.ai_extraction import ExtractionFailure, ExtractionOutcome, ResumeAIExtractor
from app.services.profile_service import ProfileService
from app.services.resume_errors import message_for
from app.services.resume_runtime import ResumeRuntime
from app.storage import StorageError, StoredObjectNotFoundError

logger = logging.getLogger(__name__)

SKIPPED = "skipped"


class _Stop(Exception):
    """Ends processing with a recorded failure code."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message or message_for(code)


class ResumeProcessor:
    def __init__(self, runtime: ResumeRuntime) -> None:
        self._runtime = runtime

    def process(self, resume_id: uuid.UUID) -> str:
        """Process one resume. Returns the final status, or ``"skipped"``."""
        with self._runtime.session_factory() as db:
            repo = ResumeRepository(db)
            now = datetime.now(UTC)
            stale_before = now - timedelta(seconds=self._runtime.stale_after_seconds)
            if not repo.claim_for_processing(resume_id, now, stale_before):
                db.rollback()
                logger.info("Resume processing skipped (not claimable): resume_id=%s", resume_id)
                return SKIPPED
            db.commit()

            resume = repo.get(resume_id)
            if resume is None:  # deleted between claim and load
                return SKIPPED
            logger.info("Resume processing started: resume_id=%s attempt=%s", resume_id, resume.attempt_count)
            try:
                status = self._run(db, resume)
            except _Stop as stop:
                db.rollback()
                status = self._fail(db, resume_id, stop.code, stop.message)
            except Exception as exc:  # last-resort guard: record the failure, keep the upload
                db.rollback()
                code = "processing_timeout" if type(exc).__name__ == "SoftTimeLimitExceeded" else "internal_error"
                logger.error(
                    "Resume processing crashed: resume_id=%s error=%s", resume_id, type(exc).__name__
                )
                status = self._fail(db, resume_id, code)
            logger.info("Resume processing finished: resume_id=%s status=%s", resume_id, status)
            return status

    # ------------------------------------------------------------------ steps
    def _run(self, db: Session, resume: Resume) -> str:
        settings = self._runtime.settings
        document = self._extract(resume, settings.resume_max_pages)

        text = clean_text(document.text, max_chars=settings.resume_max_text_chars)
        if meaningful_char_count(text) < MIN_MEANINGFUL_CHARS:
            raise _Stop("no_text")
        resume.extracted_text = text
        resume.extracted_char_count = len(text)
        if document.page_count is not None:
            resume.page_count = document.page_count
        db.commit()  # keep the text even if the AI step fails

        provider = self._runtime.llm_provider_factory()
        if provider is None:
            raise _Stop("llm_not_configured")
        extractor = ResumeAIExtractor(
            provider,
            max_attempts=settings.llm_max_attempts,
            max_input_chars=settings.llm_max_input_chars,
            sleep=self._runtime.sleep,
        )
        try:
            outcome = extractor.extract(text, document.links)
        except ExtractionFailure as failure:
            raise _Stop(failure.code, failure.message) from None

        self._save_extraction(db, resume, outcome)
        ProfileService(db).attach_extraction(resume)
        resume.processing_status = (
            ResumeStatus.NEEDS_REVIEW.value if outcome.needs_review else ResumeStatus.COMPLETED.value
        )
        resume.error_code = None
        resume.extraction_error = None
        resume.processed_at = datetime.now(UTC)
        db.commit()
        logger.info(
            "Resume extraction saved: resume_id=%s attempts=%s warnings=%s",
            resume.id, outcome.attempts, len(outcome.warnings),
        )
        return resume.processing_status

    def _extract(self, resume: Resume, max_pages: int) -> ExtractedDocument:
        try:
            data = self._runtime.storage.read(resume.storage_key)
        except StoredObjectNotFoundError:
            raise _Stop("file_missing") from None
        except StorageError:
            raise _Stop("storage_error") from None
        try:
            if resume.file_type == "pdf":
                document = extract_pdf_text(data, max_pages=max_pages)
            else:
                document = extract_docx_text(data)
        except TextExtractionError:
            raise _Stop("extraction_failed") from None
        if document.status is ExtractionStatus.SCANNED:
            raise _Stop("scanned_document")
        if document.status is ExtractionStatus.EMPTY:
            raise _Stop("no_text")
        return document

    def _save_extraction(self, db: Session, resume: Resume, outcome: ExtractionOutcome) -> None:
        repo = ResumeRepository(db)
        values = {
            "schema_version": EXTRACTION_SCHEMA_VERSION,
            "data": outcome.data.model_dump(mode="json"),
            "warnings": list(outcome.warnings),
            "needs_review": outcome.needs_review,
            "llm_provider": outcome.provider[:50],
            "llm_model": outcome.model[:200],
        }
        existing = repo.get_extraction(resume.id)
        if existing is None:
            try:
                with db.begin_nested():
                    db.add(ResumeExtraction(resume_id=resume.id, user_id=resume.user_id, **values))
                return
            except IntegrityError:  # another run inserted it first: update that row instead
                existing = repo.get_extraction(resume.id)
                if existing is None:
                    raise
        for key, value in values.items():
            setattr(existing, key, value)
        db.flush()

    def _fail(self, db: Session, resume_id: uuid.UUID, code: str, message: str | None = None) -> str:
        try:
            resume = db.get(Resume, resume_id)
            if resume is None:
                return SKIPPED
            resume.processing_status = ResumeStatus.FAILED.value
            resume.error_code = code
            resume.extraction_error = (message or message_for(code))[:500]
            resume.processed_at = datetime.now(UTC)
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.error("Could not record resume failure: resume_id=%s error=%s", resume_id, type(exc).__name__)
        logger.warning("Resume processing failed: resume_id=%s code=%s", resume_id, code)
        return ResumeStatus.FAILED.value
