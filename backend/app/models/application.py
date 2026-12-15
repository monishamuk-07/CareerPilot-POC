"""Job applications (Phase 7: application copilot), their status history and generated documents.

* ``Application`` is one job the user is tracking: an existing job
  (``source_type = 'job'``) or a pasted description (``'custom'``). The job's
  title, company, location and application link are copied when the
  application is created, so the record survives the job being removed
  (``job_id`` becomes NULL). One job can be tracked once per user.
* ``ApplicationStatusEvent`` is the append-only history of status changes.
* ``ApplicationDocument`` is one generated draft (cover letter, LinkedIn or
  email outreach, interview preparation). Each generation is a new version;
  earlier versions are kept up to a limit. ``content`` holds the validated,
  structured output with the profile facts each sentence relies on;
  ``edited_text`` holds the user's own edits.

Linked resumes and ATS analyses use ``SET NULL`` so the application and its
history stay when they are deleted. Their ownership is enforced by the service
layer (a composite owner key cannot be set to NULL without also clearing the
owner). Nothing here is ever sent anywhere: CareerPilot does not submit
applications or send messages.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.types import JSONDocument, UTCDateTime


class ApplicationStatus(StrEnum):
    SAVED = "saved"
    APPLIED = "applied"
    ASSESSMENT = "assessment"
    INTERVIEW = "interview"
    OFFERED = "offered"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class ApplicationSource(StrEnum):
    JOB = "job"
    CUSTOM = "custom"


class DocumentKind(StrEnum):
    COVER_LETTER = "cover_letter"
    OUTREACH_LINKEDIN = "outreach_linkedin"
    OUTREACH_EMAIL = "outreach_email"
    INTERVIEW_PREP = "interview_prep"


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


ACTIVE_DOCUMENT_STATUSES = (DocumentStatus.QUEUED.value, DocumentStatus.RUNNING.value)
GENERATION_METHODS = ("ai", "rules")


def _sql(values: type[StrEnum] | tuple[str, ...]) -> str:
    items = [member.value for member in values] if isinstance(values, type) else list(values)
    return ", ".join(f"'{item}'" for item in items)


class Application(TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(f"status IN ({_sql(ApplicationStatus)})", name="status_valid"),
        CheckConstraint(f"source_type IN ({_sql(ApplicationSource)})", name="source_type_valid"),
        CheckConstraint(
            "(source_type = 'custom' AND job_description IS NOT NULL) OR "
            "(source_type = 'job' AND job_description IS NULL)",
            name="description_matches_source",
        ),
        Index("ix_applications_user_id_status", "user_id", "status"),
        Index("ix_applications_user_id_updated_at", "user_id", "updated_at"),
        Index("ix_applications_job_id", "job_id"),
        Index("ix_applications_resume_id", "resume_id"),
        Index("ix_applications_ats_analysis_id", "ats_analysis_id"),
        # A job is tracked at most once per user.
        Index(
            "uq_applications_user_job",
            "user_id",
            "job_id",
            unique=True,
            sqlite_where=text("job_id IS NOT NULL"),
            postgresql_where=text("job_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    source_type: Mapped[str] = mapped_column(String(10), nullable=False)
    job_title: Mapped[str] = mapped_column(String(300), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    application_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    job_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    resume_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True
    )
    ats_analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("ats_analyses.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    status_changed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    next_step: Mapped[str | None] = mapped_column(String(200), nullable=True)
    next_step_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return f"<Application id={self.id} status={self.status}>"


class ApplicationStatusEvent(Base):
    __tablename__ = "application_status_events"
    __table_args__ = (
        CheckConstraint(
            f"from_status IS NULL OR from_status IN ({_sql(ApplicationStatus)})", name="from_status_valid"
        ),
        CheckConstraint(f"to_status IN ({_sql(ApplicationStatus)})", name="to_status_valid"),
        Index("ix_application_status_events_application_id_occurred_at", "application_id", "occurred_at"),
        Index("ix_application_status_events_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class ApplicationDocument(TimestampMixin, Base):
    __tablename__ = "application_documents"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_sql(DocumentKind)})", name="kind_valid"),
        CheckConstraint(f"status IN ({_sql(DocumentStatus)})", name="status_valid"),
        CheckConstraint(f"method IS NULL OR method IN ({_sql(GENERATION_METHODS)})", name="method_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        UniqueConstraint("application_id", "kind", "version"),
        Index("ix_application_documents_user_id_created_at", "user_id", "created_at"),
        # One queued or running generation per application and kind.
        Index(
            "uq_application_documents_one_active",
            "application_id",
            "kind",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # Generation options chosen by the user (tone, length, focus). A recipient name, if given, is stored
    # here for the owner only and is never sent to the language model.
    options: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)
    method: Mapped[str | None] = mapped_column(String(10), nullable=True)
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONDocument, nullable=True)
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONDocument, nullable=True)
    edited_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    facts_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    jd_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    llm_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    def __repr__(self) -> str:
        return f"<ApplicationDocument id={self.id} kind={self.kind} v{self.version} status={self.status}>"
