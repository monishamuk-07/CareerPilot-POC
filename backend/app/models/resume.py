"""Uploaded resume files and their processing state."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.types import UTCDateTime

if TYPE_CHECKING:
    from app.models.resume_extraction import ResumeExtraction


class ResumeStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


TERMINAL_STATUSES = frozenset({ResumeStatus.COMPLETED, ResumeStatus.FAILED, ResumeStatus.NEEDS_REVIEW})
_STATUS_SQL = ", ".join(f"'{status.value}'" for status in ResumeStatus)


class Resume(TimestampMixin, Base):
    """One uploaded resume version.

    The file lives in private storage under ``storage_key`` (server-generated,
    never derived from user input and never returned by the API).
    ``original_filename`` is a sanitised display name only.
    """

    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("storage_key"),
        # Lets child tables reference (id, user_id) so ownership is enforced by the database.
        UniqueConstraint("id", "user_id", name="uq_resumes_id_user_id"),
        CheckConstraint(f"processing_status IN ({_STATUS_SQL})", name="processing_status_valid"),
        CheckConstraint("file_type IN ('pdf', 'docx')", name="file_type_valid"),
        CheckConstraint("file_size > 0", name="file_size_positive"),
        Index("ix_resumes_user_id_created_at", "user_id", "created_at"),
        Index("ix_resumes_user_id_processing_status", "user_id", "processing_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Cleaned text, kept private to the owner. Never logged, never returned by list endpoints.
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_char_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    processing_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=ResumeStatus.UPLOADED.value,
        server_default=text(f"'{ResumeStatus.UPLOADED.value}'"),
    )
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # User-safe explanation of a failure (no stack traces, no document text).
    extraction_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    processing_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    extraction: Mapped["ResumeExtraction | None"] = relationship(
        back_populates="resume", uselist=False, lazy="select", passive_deletes=True
    )

    @property
    def status(self) -> ResumeStatus:
        return ResumeStatus(self.processing_status)

    def __repr__(self) -> str:  # never include filenames or text
        return f"<Resume id={self.id} status={self.processing_status}>"
