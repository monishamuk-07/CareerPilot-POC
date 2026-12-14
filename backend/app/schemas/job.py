"""Job discovery request and response schemas."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.job_discovery.urls import UnsafeUrlError, validate_public_url
from app.models.job import EmploymentType, SalaryInterval, WorkplaceType

EmploymentValue = Literal["full_time", "part_time", "contract", "temporary", "internship", "unknown"]
WorkplaceValue = Literal["remote", "hybrid", "onsite", "unknown"]
SortValue = Literal["newest", "relevance"]
ScopeValue = Literal["all", "shared", "mine"]
FieldOrigin = Literal["source", "extracted", "config", "user"]


class FieldSourceRead(BaseModel):
    origin: FieldOrigin
    source: str


class JobSummary(BaseModel):
    """A job card in search results."""

    id: uuid.UUID
    title: str
    company_name: str | None
    location: str | None
    country: str | None
    employment_type: EmploymentValue
    workplace_type: WorkplaceValue
    experience_min: int | None
    experience_max: int | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_interval: str | None
    salary_is_estimated: bool
    posted_at: datetime | None
    first_seen_at: datetime
    expires_at: datetime | None
    is_active: bool
    source: str
    source_label: str
    attribution: str | None
    application_url: str | None
    application_url_kind: Literal["employer", "aggregator", "unverified", "none"]
    description_excerpt: str
    description_is_snippet: bool
    skills: list[str]
    is_manual: bool
    source_count: int


class JobSourceRead(BaseModel):
    source: str
    source_label: str
    source_job_id: str
    source_url: str | None
    application_url: str | None
    match_method: Literal["new", "url", "content"]
    is_active: bool
    first_seen_at: datetime
    last_seen_at: datetime
    removed_at: datetime | None
    attribution: str | None


class JobDetail(JobSummary):
    description: str
    responsibilities: list[str]
    required_skills: list[str]
    preferred_skills: list[str]
    company_website: str | None
    source_url: str | None
    last_seen_at: datetime | None
    deactivated_at: datetime | None
    field_sources: dict[str, FieldSourceRead]
    sources: list[JobSourceRead]


class JobListResponse(BaseModel):
    items: list[JobSummary]
    page: int
    page_size: int
    total: int
    total_pages: int
    sort: SortValue


class JobSearchParams(BaseModel):
    """Validated query parameters for GET /jobs."""

    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    employment_type: list[EmploymentValue] = Field(default_factory=list, max_length=6)
    workplace_type: list[WorkplaceValue] = Field(default_factory=list, max_length=4)
    experience_min: int | None = Field(default=None, ge=0, le=40)
    experience_max: int | None = Field(default=None, ge=0, le=40)
    salary_min: float | None = Field(default=None, ge=0, le=10_000_000)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    salary_interval: Literal["year", "month", "week", "day", "hour"] | None = None
    posted_within_days: int | None = Field(default=None, ge=1, le=365)
    source: list[str] = Field(default_factory=list, max_length=10)
    scope: ScopeValue = "all"
    sort: SortValue = "newest"
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=50)

    @field_validator("q", "location", mode="after")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        return value or None

    @field_validator("source", mode="after")
    @classmethod
    def _check_sources(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item.isalnum() or len(item) > 30:
                raise ValueError("Unknown source")
        return value

    @model_validator(mode="after")
    def _check_ranges(self) -> "JobSearchParams":
        if (
            self.experience_min is not None
            and self.experience_max is not None
            and self.experience_min > self.experience_max
        ):
            raise ValueError("experience_min must not be greater than experience_max")
        return self


class FilterOption(BaseModel):
    value: str
    label: str
    count: int


class JobFiltersRead(BaseModel):
    countries: list[FilterOption]
    employment_types: list[FilterOption]
    workplace_types: list[FilterOption]
    sources: list[FilterOption]
    salary_currencies: list[FilterOption]
    total_active: int


def _check_url(value: str | None) -> str | None:
    try:
        return validate_public_url(value)
    except UnsafeUrlError as exc:
        raise ValueError(str(exc)) from None


def _single_line(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class ManualJobCreate(BaseModel):
    """A job description the user pastes in. It is visible only to that user."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: Annotated[str, Field(min_length=2, max_length=300), AfterValidator(_single_line)]
    company_name: Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_single_line)]
    description: str = Field(min_length=30, max_length=30_000)
    location: Annotated[str | None, Field(max_length=300), AfterValidator(_single_line)] = None
    country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    employment_type: EmploymentType | None = None
    workplace_type: WorkplaceType | None = None
    application_url: Annotated[str | None, Field(max_length=2000), AfterValidator(_check_url)] = None
    salary_min: float | None = Field(default=None, ge=0, le=10_000_000)
    salary_max: float | None = Field(default=None, ge=0, le=10_000_000)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    salary_interval: SalaryInterval | None = None

    @model_validator(mode="after")
    def _check_salary(self) -> "ManualJobCreate":
        if self.salary_min is not None and self.salary_max is not None and self.salary_min > self.salary_max:
            raise ValueError("salary_min must not be greater than salary_max")
        if (self.salary_min is not None or self.salary_max is not None) and not self.salary_currency:
            raise ValueError("salary_currency is required when a salary is given")
        return self


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sources: list[str] = Field(default_factory=list, max_length=10)


class IngestAccepted(BaseModel):
    queued: list[str]
    skipped: dict[str, str]
    mode: Literal["celery", "inline"]


class SourceRunRead(BaseModel):
    id: uuid.UUID
    source: str
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    stats: dict[str, int]
    error_code: str | None
    error_message: str | None
    feed_errors: list[dict[str, Any]]


class JobSourceStatus(BaseModel):
    name: str
    label: str
    kind: Literal["ats", "aggregator"]
    requires_credentials: bool
    configured: bool
    feeds: list[str]
    attribution: str | None
    active_jobs: int
    last_run: SourceRunRead | None
    last_success_at: datetime | None
    running: bool


class JobSourcesRead(BaseModel):
    sources: list[JobSourceStatus]
    schedule_minutes: int
    ingestion_mode: Literal["celery", "inline"]
    can_trigger: bool


class IngestionStatusRead(BaseModel):
    runs: list[SourceRunRead]
    running: list[str]
