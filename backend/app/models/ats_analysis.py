"""ATS resume analyses (Phase 6) and their results.

One ``AtsAnalysis`` row is one request to compare one of the user's resumes with
one job description: an existing job (``source_type = 'job'``) or a pasted
description (``'custom'``). It tracks background processing and keeps the
fingerprints of its inputs, so an analysis whose resume, job, or scoring
settings changed afterwards is reported as outdated. Running the analysis again
creates a new row: earlier results stay in the history.

Results are stored in child tables (score components, keyword results,
structure checks, recommendations) that are replaced as a whole when a failed
analysis is retried. Deleting the resume deletes its analyses (composite foreign
key on resume and owner); deleting a job keeps the analysis with its stored
title.

Personal data kept here is limited to what the owner needs to read the result:
no resume text, no contact details (structure checks store booleans only).
Recommendations may quote a short passage of the owner's resume.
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
    ForeignKeyConstraint,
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
from app.models.types import JSONDocument, UTCDateTime


class AtsStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AtsSource(StrEnum):
    JOB = "job"
    CUSTOM = "custom"


ACTIVE_ATS_STATUSES = (AtsStatus.QUEUED.value, AtsStatus.RUNNING.value)
ATS_COMPONENTS = ("keywords", "skills", "experience", "relevance", "structure")
AI_STATUSES = ("disabled", "succeeded", "partial", "failed")
KEYWORD_KINDS = ("skill", "domain_term")
KEYWORD_IMPORTANCE = ("required", "preferred", "mentioned")
MATCH_TYPES = ("exact", "synonym", "contextual", "missing")
CHECK_STATUSES = ("pass", "warning", "fail", "not_applicable")
RECOMMENDATION_CATEGORIES = (
    "summary", "skills", "experience", "projects", "keywords", "section_organization", "formatting"
)
RECOMMENDATION_ORIGINS = ("rule", "ai")


def _sql(values: tuple[str, ...] | type[StrEnum]) -> str:
    items = [member.value for member in values] if isinstance(values, type) else list(values)
    return ", ".join(f"'{item}'" for item in items)


def _range(column: str, nullable: bool = True) -> CheckConstraint:
    condition = f"{column} >= 0 AND {column} <= 100"
    if nullable:
        condition = f"{column} IS NULL OR ({condition})"
    return CheckConstraint(condition, name=f"{column}_range")


class AtsAnalysis(TimestampMixin, Base):
    __tablename__ = "ats_analyses"
    __table_args__ = (
        ForeignKeyConstraint(
            ["resume_id", "user_id"],
            ["resumes.id", "resumes.user_id"],
            ondelete="CASCADE",
            name="fk_ats_analyses_resume_owner",
        ),
        CheckConstraint(f"status IN ({_sql(AtsStatus)})", name="status_valid"),
        CheckConstraint(f"source_type IN ({_sql(AtsSource)})", name="source_type_valid"),
        CheckConstraint(f"ai_status IS NULL OR ai_status IN ({_sql(AI_STATUSES)})", name="ai_status_valid"),
        # A pasted description is stored with the analysis; an existing job is read from ``jobs``.
        CheckConstraint(
            "(source_type = 'custom' AND job_description IS NOT NULL) OR "
            "(source_type = 'job' AND job_description IS NULL)",
            name="description_matches_source",
        ),
        _range("overall_score"),
        CheckConstraint(
            "data_completeness IS NULL OR (data_completeness >= 0 AND data_completeness <= 1)",
            name="data_completeness_range",
        ),
        Index("ix_ats_analyses_user_id_created_at", "user_id", "created_at"),
        Index("ix_ats_analyses_user_id_resume_id", "user_id", "resume_id"),
        Index("ix_ats_analyses_job_id", "job_id"),
        # One queued or running analysis per user, resume and job description: a repeated
        # request while it runs returns the same analysis instead of starting another one.
        Index(
            "uq_ats_analyses_one_active",
            "user_id",
            "resume_id",
            "jd_fingerprint",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    resume_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    source_type: Mapped[str] = mapped_column(String(10), nullable=False)
    # Shown in the history even after the job is removed.
    job_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    job_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    overall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    label: Mapped[str | None] = mapped_column(String(10), nullable=True)
    data_completeness: Mapped[float | None] = mapped_column(Float, nullable=True)

    resume_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    jd_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(40), nullable=False)

    # Structured job requirements (app.ats.schemas.JDRequirements, versioned).
    jd_requirements: Mapped[dict[str, Any] | None] = mapped_column(JSONDocument, nullable=True)
    # Explanations that are not rows: summary lines, skill/experience/responsibility breakdowns, AI step status.
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONDocument, nullable=True)
    ai_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    llm_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(200), nullable=True)

    components: Mapped[list["AtsScoreComponent"]] = relationship(
        lazy="select", cascade="all, delete-orphan", passive_deletes=True, order_by="AtsScoreComponent.position"
    )
    keywords: Mapped[list["AtsKeywordResult"]] = relationship(
        lazy="select", cascade="all, delete-orphan", passive_deletes=True, order_by="AtsKeywordResult.position"
    )
    checks: Mapped[list["AtsStructureCheck"]] = relationship(
        lazy="select", cascade="all, delete-orphan", passive_deletes=True, order_by="AtsStructureCheck.position"
    )
    recommendations: Mapped[list["AtsRecommendation"]] = relationship(
        lazy="select", cascade="all, delete-orphan", passive_deletes=True, order_by="AtsRecommendation.position"
    )

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_ATS_STATUSES

    def __repr__(self) -> str:  # never include job or resume text
        return f"<AtsAnalysis id={self.id} status={self.status}>"


def _analysis_fk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, ForeignKey("ats_analyses.id", ondelete="CASCADE"), nullable=False)


class AtsScoreComponent(Base):
    __tablename__ = "ats_score_components"
    __table_args__ = (
        UniqueConstraint("analysis_id", "component"),
        CheckConstraint(f"component IN ({_sql(ATS_COMPONENTS)})", name="component_valid"),
        _range("score"),
        CheckConstraint("weight >= 0 AND weight <= 1", name="weight_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    analysis_id: Mapped[uuid.UUID] = _analysis_fk()
    component: Mapped[str] = mapped_column(String(20), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL = could not be assessed from the job description; see the explanation.
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    contribution: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)


class AtsKeywordResult(Base):
    __tablename__ = "ats_keyword_results"
    __table_args__ = (
        UniqueConstraint("analysis_id", "keyword_key"),
        CheckConstraint(f"kind IN ({_sql(KEYWORD_KINDS)})", name="kind_valid"),
        CheckConstraint(f"importance IN ({_sql(KEYWORD_IMPORTANCE)})", name="importance_valid"),
        CheckConstraint(f"match_type IN ({_sql(MATCH_TYPES)})", name="match_type_valid"),
        CheckConstraint("credit >= 0 AND credit <= 1", name="credit_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    analysis_id: Mapped[uuid.UUID] = _analysis_fk()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    keyword: Mapped[str] = mapped_column(String(100), nullable=False)
    keyword_key: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    importance: Mapped[str] = mapped_column(String(20), nullable=False)
    match_type: Mapped[str] = mapped_column(String(20), nullable=False)
    credit: Mapped[float] = mapped_column(Float, nullable=False)
    # Resume sections where it appears (e.g. ["skills", "experience"]), never the text itself.
    sections: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)


class AtsStructureCheck(Base):
    __tablename__ = "ats_structure_checks"
    __table_args__ = (
        UniqueConstraint("analysis_id", "check_id"),
        CheckConstraint(f"status IN ({_sql(CHECK_STATUSES)})", name="status_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    analysis_id: Mapped[uuid.UUID] = _analysis_fk()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    check_id: Mapped[str] = mapped_column(String(40), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(String(1000), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)


class AtsRecommendation(Base):
    __tablename__ = "ats_recommendations"
    __table_args__ = (
        UniqueConstraint("analysis_id", "position"),
        CheckConstraint(f"category IN ({_sql(RECOMMENDATION_CATEGORIES)})", name="category_valid"),
        CheckConstraint(f"origin IN ({_sql(RECOMMENDATION_ORIGINS)})", name="origin_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    analysis_id: Mapped[uuid.UUID] = _analysis_fk()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    origin: Mapped[str] = mapped_column(String(10), nullable=False)
    current_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    related_requirement: Mapped[str | None] = mapped_column(String(400), nullable=True)
    requires_verification: Mapped[bool] = mapped_column(Boolean, nullable=False)
