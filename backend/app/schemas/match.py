"""Job match responses and query parameters.

Scores are job relevance estimates on a 0-100 scale. They are not a
probability of being hired. Embeddings are never part of a response.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.job import JobSummary

MatchSort = Literal["score", "newest"]
MatchLabel = Literal["strong", "good", "fair", "low"]
ComponentStatus = Literal["known", "unknown"]
StaleReason = Literal["profile_changed", "job_changed", "scoring_changed", "model_changed"]
EmploymentValue = Literal["full_time", "part_time", "contract", "temporary", "internship", "unknown"]
WorkplaceValue = Literal["remote", "hybrid", "onsite", "unknown"]


class MatchListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_score: float | None = Field(default=None, ge=0, le=100)
    label: list[MatchLabel] = Field(default_factory=list, max_length=4)
    employment_type: list[EmploymentValue] = Field(default_factory=list, max_length=6)
    workplace_type: list[WorkplaceValue] = Field(default_factory=list, max_length=4)
    country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    sort: MatchSort = "score"
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=50)

    @field_validator("country", mode="after")
    @classmethod
    def _upper(cls, value: str | None) -> str | None:
        return value.upper() if value else None


class ComponentRead(BaseModel):
    score: float | None = Field(description="0-100, or null when it could not be assessed")
    status: ComponentStatus
    weight: float
    contribution: float = Field(description="Points this component adds to the overall score")


class ComponentsRead(BaseModel):
    semantic: ComponentRead
    skills: ComponentRead
    experience: ComponentRead


class MatchItem(BaseModel):
    id: uuid.UUID
    job: JobSummary
    overall_score: float
    label: MatchLabel
    components: ComponentsRead
    matched_skills: list[str]
    missing_skills: list[str]
    weak_skills: list[str]
    explanation: list[str]
    unknown_components: list[str]
    data_completeness: float = Field(description="Share of the score weight that rests on known information (0-1)")
    is_stale: bool
    stale_reasons: list[StaleReason]
    computed_at: datetime


class SkillRow(BaseModel):
    skill: str
    status: Literal["matched", "weak", "missing"]
    evidence: list[str]


class SkillBreakdown(BaseModel):
    status: ComponentStatus
    basis: Literal["required", "required_and_preferred", "preferred", "mentioned", "none"]
    score: float | None
    required: list[SkillRow]
    preferred: list[SkillRow]
    note: str | None


class RelevantRole(BaseModel):
    job_title: str | None
    company: str | None
    start_date: str | None
    end_date: str | None
    is_current: bool
    shared_skills: list[str]
    shared_title_terms: list[str]


class ExperienceBreakdown(BaseModel):
    status: ComponentStatus
    fit: Literal["meets", "above_range", "below", "ambiguous", "job_unspecified", "candidate_unknown"]
    score: float | None
    required_min_years: int | None
    required_max_years: int | None
    candidate_min_years: float
    candidate_max_years: float | None
    candidate_exact: bool
    undated_entries: int
    relevant_roles: list[RelevantRole]
    note: str | None


class FormulaRead(BaseModel):
    weights: dict[str, float]
    unknown_component_score: float
    semantic_floor: float
    semantic_ceiling: float
    scoring_version: str
    description: str = (
        "overall = semantic x weight + skills x weight + experience x weight, each on 0-100. A component that "
        "cannot be assessed counts as the neutral unknown score or the semantic score, whichever is lower. "
        "This is a relevance estimate, not a hiring probability."
    )


class MatchDetail(MatchItem):
    similarity: float = Field(description="Cosine similarity of the profile and job embeddings (-1 to 1)")
    skills: SkillBreakdown
    experience: ExperienceBreakdown
    candidate_unrecognised_skills: list[str]
    formula: FormulaRead


class MatchListResponse(BaseModel):
    items: list[MatchItem]
    page: int
    page_size: int
    total: int
    total_pages: int
    sort: MatchSort


class MatchRunRead(BaseModel):
    id: uuid.UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    trigger: Literal["manual", "scheduled", "cli"]
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    jobs_considered: int
    jobs_embedded: int
    matches_saved: int
    matches_removed: int
    error_code: str | None
    error_message: str | None


class RefreshAccepted(BaseModel):
    run: MatchRunRead
    created: bool = Field(description="False when a refresh was already queued or running")
    mode: Literal["celery", "inline"]


class SkillCount(BaseModel):
    name: str
    count: int


class EmbeddingInfo(BaseModel):
    provider: str
    model: str
    dimensions: int


class MatchSummaryRead(BaseModel):
    has_profile: bool
    profile_ready: bool
    profile_gaps: list[Literal["skills", "work_experience", "work_dates"]]
    total_matches: int
    by_label: dict[MatchLabel, int]
    stale_matches: int
    stale_reasons: list[StaleReason]
    last_run: MatchRunRead | None
    active_run: MatchRunRead | None
    last_success_at: datetime | None
    top_matched_skills: list[SkillCount]
    top_missing_skills: list[SkillCount]
    active_jobs: int
    embedding: EmbeddingInfo
    formula: FormulaRead
