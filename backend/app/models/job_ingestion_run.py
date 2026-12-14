"""One ingestion run for one provider, with its statistics and outcome."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.types import JSONDocument, UTCDateTime


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"  # every feed was fetched and stored
    PARTIAL = "partial"  # some feeds failed; the others were stored
    FAILED = "failed"  # nothing could be fetched; existing jobs were left untouched


class RunTrigger(StrEnum):
    SCHEDULED = "scheduled"
    MANUAL = "manual"
    CLI = "cli"


SUCCESSFUL_STATUSES = (RunStatus.SUCCEEDED.value, RunStatus.PARTIAL.value)
_COUNTERS = (
    "feeds_total",
    "feeds_succeeded",
    "fetched",
    "created",
    "updated",
    "unchanged",
    "linked_duplicates",
    "invalid",
    "deactivated",
)


def _values(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


def _counter() -> Mapped[int]:
    return mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


class JobIngestionRun(TimestampMixin, Base):
    __tablename__ = "job_ingestion_runs"
    __table_args__ = (
        CheckConstraint(f"status IN ({_values(RunStatus)})", name="status_valid"),
        CheckConstraint(f"trigger IN ({_values(RunTrigger)})", name="trigger_valid"),
        Index("ix_job_ingestion_runs_source_started_at", "source", "started_at"),
        # At most one running ingestion per provider, enforced by the database.
        Index(
            "uq_job_ingestion_runs_one_running",
            "source",
            unique=True,
            sqlite_where=text("status = 'running'"),
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    feeds_total: Mapped[int] = _counter()
    feeds_succeeded: Mapped[int] = _counter()
    fetched: Mapped[int] = _counter()
    created: Mapped[int] = _counter()
    updated: Mapped[int] = _counter()
    unchanged: Mapped[int] = _counter()
    linked_duplicates: Mapped[int] = _counter()
    invalid: Mapped[int] = _counter()
    deactivated: Mapped[int] = _counter()

    # Safe error code and message (never a URL, credential, or provider response body).
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # [{"feed": "greenhouse:acme", "code": "timeout", "retryable": true}, ...]
    feed_errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONDocument, nullable=False, default=list)

    def stats(self) -> dict[str, int]:
        return {name: getattr(self, name) for name in _COUNTERS}

    def __repr__(self) -> str:
        return f"<JobIngestionRun source={self.source} status={self.status}>"
