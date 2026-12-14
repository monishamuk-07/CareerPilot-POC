"""User-specific job match results and the refresh runs that produce them."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.job import Job
from app.models.types import JSONDocument, UTCDateTime


class MatchRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MatchRunTrigger(StrEnum):
    MANUAL = "manual"
    SCHEDULED = "scheduled"
    CLI = "cli"


ACTIVE_RUN_STATUSES = (MatchRunStatus.QUEUED.value, MatchRunStatus.RUNNING.value)


def _values(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


def _counter() -> Mapped[int]:
    return mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


def _score_check(column: str, nullable: bool = False) -> CheckConstraint:
    condition = f"{column} >= 0 AND {column} <= 100"
    if nullable:
        condition = f"{column} IS NULL OR ({condition})"
    return CheckConstraint(condition, name=f"{column}_range")


class MatchRun(TimestampMixin, Base):
    """One "refresh my matches" request, processed in the background."""

    __tablename__ = "match_runs"
    __table_args__ = (
        CheckConstraint(f"status IN ({_values(MatchRunStatus)})", name="status_valid"),
        CheckConstraint(f"trigger IN ({_values(MatchRunTrigger)})", name="trigger_valid"),
        Index("ix_match_runs_user_id_created_at", "user_id", "created_at"),
        # At most one queued or running refresh per user, enforced by the database.
        Index(
            "uq_match_runs_one_active",
            "user_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = _counter()
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    jobs_considered: Mapped[int] = _counter()
    jobs_embedded: Mapped[int] = _counter()
    matches_saved: Mapped[int] = _counter()
    matches_removed: Mapped[int] = _counter()

    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_RUN_STATUSES


class JobMatch(TimestampMixin, Base):
    """How well one job matches one user's profile, with the full explanation.

    ``profile_hash``, ``job_hash`` and ``scoring_version`` record the inputs the
    score was computed from. When any of them differs from the current value the
    match is reported as stale until the next refresh recalculates it in place
    (one row per user and job, never duplicated).
    """

    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        Index("ix_job_matches_user_id_overall_score", "user_id", "overall_score"),
        Index("ix_job_matches_job_id", "job_id"),
        _score_check("overall_score"),
        _score_check("semantic_score"),
        _score_check("skill_score", nullable=True),
        _score_check("experience_score", nullable=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    job_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("match_runs.id", ondelete="SET NULL"), nullable=True
    )

    overall_score: Mapped[float] = mapped_column(Float, nullable=False)
    semantic_score: Mapped[float] = mapped_column(Float, nullable=False)
    # NULL = could not be assessed (missing information); see ``details`` for why.
    skill_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    experience_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    matched_skills: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    missing_skills: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    details: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)

    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    job_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(40), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    job: Mapped[Job] = relationship(lazy="raise")
