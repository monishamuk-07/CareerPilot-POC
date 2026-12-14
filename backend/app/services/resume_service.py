"""Resume use cases for the signed-in user: upload, list, inspect, retry, delete.

Every method receives the user from the verified session and scopes all
queries to that user. Another user's resume is indistinguishable from one that
does not exist (both raise ``ResumeNotFoundError``).
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models.candidate_profile import CandidateProfile
from app.models.resume import Resume, ResumeStatus
from app.models.user import User
from app.parsers.file_validation import ValidatedUpload, validate_resume_upload
from app.repositories.candidate_profile_repository import CandidateProfileRepository
from app.repositories.resume_repository import ResumeRepository
from app.schemas.resume import ResumeExtractionRead, ResumeRead, ResumeStatusRead
from app.schemas.resume_extraction import upgrade_profile_data
from app.services.exceptions import DomainError
from app.services.experience import total_experience
from app.services.profile_service import ProfileService
from app.services.resume_errors import is_retryable
from app.services.resume_runtime import ResumeRuntime
from app.storage import StorageError
from app.storage.base import new_storage_key

logger = logging.getLogger(__name__)

# An "uploaded" resume not picked up within this time suggests no worker is running.
QUEUE_STALL_SECONDS = 120


class ResumeNotFoundError(DomainError):
    """No resume with this id belongs to the user."""


class ResumeLimitError(DomainError):
    """The user has too many resumes in total."""


class ResumePendingLimitError(DomainError):
    """The user already has the maximum number of resumes waiting or processing."""


class ResumeNotRetryableError(DomainError):
    """Processing cannot be retried in the resume's current state."""


class ResumeBusyError(DomainError):
    """The resume is being processed and cannot be deleted right now."""


class ResumeStorageError(DomainError):
    """The file could not be stored or read."""


class ExtractionNotReadyError(DomainError):
    """The resume has no AI extraction (yet)."""


@dataclass(frozen=True, slots=True)
class DownloadableFile:
    content: bytes
    mime_type: str
    filename: str


class ResumeService:
    def __init__(self, db: Session, runtime: ResumeRuntime) -> None:
        self._db = db
        self._runtime = runtime
        self._resumes = ResumeRepository(db)
        self._profiles = CandidateProfileRepository(db)

    # ------------------------------------------------------------------ upload
    def upload(self, user: User, data: bytes, filename: str | None, content_type: str | None) -> Resume:
        settings = self._runtime.settings
        validated: ValidatedUpload = validate_resume_upload(
            data,
            filename,
            content_type,
            max_bytes=settings.resume_max_upload_bytes,
            max_pages=settings.resume_max_pages,
        )
        if self._resumes.count_for_user(user.id) >= settings.resume_max_per_user:
            raise ResumeLimitError
        if self._resumes.count_pending_for_user(user.id) >= settings.resume_max_pending_per_user:
            raise ResumePendingLimitError

        key = new_storage_key(user.id, validated.file_type)
        try:
            self._runtime.storage.save(key, data)
        except StorageError:
            raise ResumeStorageError from None

        resume = Resume(
            user_id=user.id,
            original_filename=validated.display_filename,
            storage_key=key,
            file_type=validated.file_type,
            mime_type=validated.mime_type,
            file_size=validated.size,
            sha256=hashlib.sha256(data).hexdigest(),
            page_count=validated.page_count,
            processing_status=ResumeStatus.UPLOADED.value,
            # Explicit microsecond timestamp: "newest upload" decides which resume feeds the
            # profile, and some databases' server clocks only have one-second resolution.
            created_at=datetime.now(UTC),
        )
        try:
            self._resumes.add(resume)
            self._db.commit()
        except Exception:
            self._db.rollback()
            self._delete_file_quietly(key)
            raise
        self._db.refresh(resume)
        logger.info(
            "Resume uploaded: user_id=%s resume_id=%s type=%s size=%s",
            user.id, resume.id, resume.file_type, resume.file_size,
        )
        return resume

    # ------------------------------------------------------------------ reads
    def get(self, user: User, resume_id: uuid.UUID) -> Resume:
        resume = self._resumes.get_for_user(resume_id, user.id)
        if resume is None:
            raise ResumeNotFoundError
        return resume

    def list(self, user: User) -> list[ResumeRead]:
        resumes = self._resumes.list_for_user(user.id)
        extracted = self._resumes.extraction_resume_ids(user.id)
        source_id = self._source_resume_id(user.id)
        return [self.to_read(resume, resume.id in extracted, source_id) for resume in resumes]

    def read(self, user: User, resume_id: uuid.UUID) -> ResumeRead:
        resume = self.get(user, resume_id)
        has_extraction = self._resumes.get_extraction_for_user(resume.id, user.id) is not None
        return self.to_read(resume, has_extraction, self._source_resume_id(user.id))

    def status(self, user: User, resume_id: uuid.UUID) -> ResumeStatusRead:
        resume = self.get(user, resume_id)
        has_extraction = self._resumes.get_extraction_for_user(resume.id, user.id) is not None
        return ResumeStatusRead(
            id=resume.id,
            processing_status=resume.processing_status,  # type: ignore[arg-type]
            error_code=resume.error_code,
            extraction_error=resume.extraction_error,
            can_retry=self._can_retry(resume),
            has_extraction=has_extraction,
            is_stalled=self._is_stalled(resume),
            updated_at=resume.updated_at,
            processed_at=resume.processed_at,
        )

    def extraction(self, user: User, resume_id: uuid.UUID) -> ResumeExtractionRead:
        resume = self.get(user, resume_id)
        extraction = self._resumes.get_extraction_for_user(resume.id, user.id)
        if extraction is None:
            raise ExtractionNotReadyError
        data = upgrade_profile_data(extraction.schema_version, extraction.data)
        experience = total_experience(data.work_experience)
        return ResumeExtractionRead(
            resume_id=resume.id,
            schema_version=extraction.schema_version,
            needs_review=extraction.needs_review,
            warnings=list(extraction.warnings),
            data=data,
            total_experience_years=experience.years if experience else None,
            created_at=extraction.created_at,
        )

    def download(self, user: User, resume_id: uuid.UUID) -> DownloadableFile:
        resume = self.get(user, resume_id)  # ownership check before touching storage
        try:
            content = self._runtime.storage.read(resume.storage_key)
        except StorageError:
            raise ResumeStorageError from None
        return DownloadableFile(content=content, mime_type=resume.mime_type, filename=resume.original_filename)

    # ------------------------------------------------------------------ state changes
    def prepare_retry(self, user: User, resume_id: uuid.UUID) -> Resume:
        """Reset a failed (retryable) or stalled resume to ``uploaded`` so it can be queued again."""
        resume = self.get(user, resume_id)
        if not self._can_retry(resume):
            raise ResumeNotRetryableError
        resume.processing_status = ResumeStatus.UPLOADED.value
        resume.error_code = None
        resume.extraction_error = None
        resume.processing_started_at = None
        resume.processed_at = None
        self._db.commit()
        self._db.refresh(resume)
        logger.info("Resume processing retry requested: user_id=%s resume_id=%s", user.id, resume.id)
        return resume

    def delete(self, user: User, resume_id: uuid.UUID) -> None:
        resume = self.get(user, resume_id)
        if resume.processing_status == ResumeStatus.PROCESSING.value and not self._is_stalled(resume):
            raise ResumeBusyError
        key = resume.storage_key
        ProfileService(self._db).detach_resume(user.id, resume.id)
        self._resumes.delete(resume)  # extraction rows cascade
        self._db.commit()
        self._delete_file_quietly(key)
        logger.info("Resume deleted: user_id=%s resume_id=%s", user.id, resume_id)

    # ------------------------------------------------------------------ helpers
    def to_read(self, resume: Resume, has_extraction: bool, source_id: uuid.UUID | None) -> ResumeRead:
        return ResumeRead(
            id=resume.id,
            original_filename=resume.original_filename,
            file_type=resume.file_type,  # type: ignore[arg-type]
            file_size=resume.file_size,
            page_count=resume.page_count,
            processing_status=resume.processing_status,  # type: ignore[arg-type]
            error_code=resume.error_code,
            extraction_error=resume.extraction_error,
            can_retry=self._can_retry(resume),
            has_extraction=has_extraction,
            is_profile_source=source_id == resume.id,
            created_at=resume.created_at,
            updated_at=resume.updated_at,
            processed_at=resume.processed_at,
        )

    def _source_resume_id(self, user_id: uuid.UUID) -> uuid.UUID | None:
        profile: CandidateProfile | None = self._profiles.get_for_user(user_id)
        return profile.source_resume_id if profile else None

    def _is_stalled(self, resume: Resume) -> bool:
        now = datetime.now(UTC)
        if resume.processing_status == ResumeStatus.PROCESSING.value:
            started = resume.processing_started_at or resume.updated_at
            return started < now - timedelta(seconds=self._runtime.stale_after_seconds)
        if resume.processing_status == ResumeStatus.UPLOADED.value:
            return resume.updated_at < now - timedelta(seconds=QUEUE_STALL_SECONDS)
        return False

    def _can_retry(self, resume: Resume) -> bool:
        if resume.processing_status == ResumeStatus.FAILED.value:
            return is_retryable(resume.error_code)
        return self._is_stalled(resume)

    def _delete_file_quietly(self, key: str) -> None:
        try:
            self._runtime.storage.delete(key)
        except StorageError:
            logger.error("Could not delete stored resume file (orphaned key)")
