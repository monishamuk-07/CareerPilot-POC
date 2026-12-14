"""Job listings and the source listings that are linked to them.

A ``Job`` is the canonical record shown to users. Every listing received from a
provider is kept as a ``JobSourceListing`` row, even when it was recognised as a
duplicate of an existing job, so source attribution is never lost.

Shared jobs (``owner_user_id IS NULL``) come from providers and are visible to
every signed-in user. Manual jobs (``source = 'manual'``) belong to the user who
added them and are visible only to that user.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.types import JSONDocument, UTCDateTime


class EmploymentType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    TEMPORARY = "temporary"
    INTERNSHIP = "internship"
    UNKNOWN = "unknown"


class WorkplaceType(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"
    UNKNOWN = "unknown"


class ApplicationUrlKind(StrEnum):
    EMPLOYER = "employer"  # the employer's own job board (Greenhouse, Lever)
    AGGREGATOR = "aggregator"  # a redirect through a job search engine (Adzuna, Jooble)
    UNVERIFIED = "unverified"  # entered by a user; not checked
    NONE = "none"


class SalaryInterval(StrEnum):
    YEAR = "year"
    MONTH = "month"
    WEEK = "week"
    DAY = "day"
    HOUR = "hour"


class MatchMethod(StrEnum):
    NEW = "new"  # the listing created the job
    URL = "url"  # same canonical employer URL as an existing job
    CONTENT = "content"  # same company, title and location, and matching description


MANUAL_SOURCE = "manual"


def _sql_values(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source", "source_job_id", name="uq_jobs_source_source_job_id"),
        CheckConstraint(
            f"employment_type IN ({_sql_values(EmploymentType)})", name="employment_type_valid"
        ),
        CheckConstraint(f"workplace_type IN ({_sql_values(WorkplaceType)})", name="workplace_type_valid"),
        CheckConstraint(
            f"application_url_kind IN ({_sql_values(ApplicationUrlKind)})",
            name="application_url_kind_valid",
        ),
        CheckConstraint(
            f"salary_interval IS NULL OR salary_interval IN ({_sql_values(SalaryInterval)})",
            name="salary_interval_valid",
        ),
        CheckConstraint(
            "experience_min IS NULL OR experience_min >= 0", name="experience_min_non_negative"
        ),
        CheckConstraint(
            "experience_min IS NULL OR experience_max IS NULL OR experience_min <= experience_max",
            name="experience_range_valid",
        ),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="salary_range_valid",
        ),
        # Manual jobs always have an owner; provider jobs never do.
        CheckConstraint(
            "(source = 'manual' AND owner_user_id IS NOT NULL) OR "
            "(source <> 'manual' AND owner_user_id IS NULL)",
            name="owner_matches_source",
        ),
        Index("ix_jobs_active_posted", "is_active", "posted_at"),
        Index("ix_jobs_owner_user_id_created_at", "owner_user_id", "created_at"),
        Index("ix_jobs_dedup_key", "dedup_key"),
        Index("ix_jobs_canonical_url_hash", "canonical_url_hash"),
        Index("ix_jobs_content_hash", "content_hash"),
        Index("ix_jobs_country", "country"),
        Index("ix_jobs_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    # Primary source: the listing whose data the job shows.
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    source_job_id: Mapped[str] = mapped_column(String(200), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    title_normalized: Mapped[str] = mapped_column(String(300), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    company_normalized: Mapped[str | None] = mapped_column(String(200), nullable=True)
    company_website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    location_normalized: Mapped[str | None] = mapped_column(String(300), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    employment_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EmploymentType.UNKNOWN.value, server_default=text("'unknown'")
    )
    workplace_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default=WorkplaceType.UNKNOWN.value, server_default=text("'unknown'")
    )

    # Plain text only (HTML is converted on ingestion); rendered as text, never as HTML.
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Search APIs (Adzuna, Jooble) only return a short snippet of the description.
    description_is_snippet: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    responsibilities: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    required_skills: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    preferred_skills: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    # Every recognised skill mentioned anywhere in the posting (superset of the two lists above).
    skills: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)

    experience_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    experience_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    salary_interval: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # True when the provider says the salary is its own estimate (Adzuna "salary_is_predicted").
    salary_is_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    application_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    application_url_kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ApplicationUrlKind.NONE.value, server_default=text("'none'")
    )
    # Normalised employer URL used to recognise the same posting from different sources.
    canonical_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    canonical_url_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    posted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    deactivated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    # Fingerprint of the normalised description, and of company + title + location.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dedup_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Where each derived value came from: {"salary": {"origin": "source", "source": "lever"}, ...}
    field_sources: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)

    listings: Mapped[list["JobSourceListing"]] = relationship(
        back_populates="job", lazy="select", passive_deletes=True, order_by="JobSourceListing.first_seen_at"
    )

    @property
    def is_manual(self) -> bool:
        return self.source == MANUAL_SOURCE

    def __repr__(self) -> str:
        return f"<Job id={self.id} source={self.source}>"


class JobSourceListing(TimestampMixin, Base):
    """One listing as published by one source. Several listings can point at one job."""

    __tablename__ = "job_source_listings"
    __table_args__ = (
        UniqueConstraint("source", "source_job_id", name="uq_job_source_listings_source_source_job_id"),
        CheckConstraint(f"match_method IN ({_sql_values(MatchMethod)})", name="match_method_valid"),
        Index("ix_job_source_listings_job_id", "job_id"),
        Index("ix_job_source_listings_feed_active", "source_feed", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    source_job_id: Mapped[str] = mapped_column(String(200), nullable=False)
    # The configured feed that returned it, e.g. "greenhouse:acme" or "adzuna:gb:python developer".
    source_feed: Mapped[str] = mapped_column(String(300), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    application_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    # Hash of the normalised listing; unchanged listings are not rewritten.
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    match_method: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    job: Mapped[Job] = relationship(back_populates="listings")

    def __repr__(self) -> str:
        return f"<JobSourceListing source={self.source} id={self.source_job_id}>"
