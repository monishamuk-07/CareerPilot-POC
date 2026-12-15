"""Application tracker requests and responses (Phase 7: application copilot).

CareerPilot only records what the user does: it never submits an application
or sends a message.
"""

import unicodedata
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.job import _check_url

ApplicationStatusValue = Literal["saved", "applied", "assessment", "interview", "offered", "rejected", "withdrawn"]
APPLICATION_STATUSES: tuple[str, ...] = ("saved", "applied", "assessment", "interview", "offered", "rejected",
                                         "withdrawn")
SourceType = Literal["job", "custom"]
SortValue = Literal["updated", "created", "status_changed", "next_step"]
MAX_NOTES_CHARS = 10_000
MAX_EVENT_NOTE_CHARS = 1_000


def _single_line(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    return text or None


def _multiline(value: str | None) -> str | None:
    """Keep line breaks; drop other control characters and trailing blank space."""
    if value is None:
        return None
    text = "".join(ch for ch in value.replace("\r\n", "\n").replace("\r", "\n")
                   if ch in "\n\t" or unicodedata.category(ch) != "Cc").strip()
    return text or None


SingleLine300 = Annotated[str | None, Field(max_length=300), AfterValidator(_single_line)]
SingleLine200 = Annotated[str | None, Field(max_length=200), AfterValidator(_single_line)]
Url = Annotated[str | None, Field(max_length=2000), AfterValidator(_check_url)]
Notes = Annotated[str | None, Field(max_length=MAX_NOTES_CHARS), AfterValidator(_multiline)]


class ApplicationCreate(BaseModel):
    """Exactly one of ``job_id`` (a saved or discovered job) or ``job_description`` (pasted text)."""

    model_config = ConfigDict(extra="forbid")

    job_id: uuid.UUID | None = None
    # Length is checked against ATS_JD_MIN_CHARS / ATS_JD_MAX_CHARS by the service; this is a hard cap.
    job_description: str | None = Field(default=None, max_length=100_000)
    job_title: SingleLine300 = None
    company_name: SingleLine200 = None
    location: SingleLine200 = None
    application_url: Url = None
    status: ApplicationStatusValue = "saved"
    resume_id: uuid.UUID | None = None
    ats_analysis_id: uuid.UUID | None = None
    notes: Notes = None

    @model_validator(mode="after")
    def _one_source(self) -> "ApplicationCreate":
        if (self.job_id is None) == (self.job_description is None):
            raise ValueError("Choose an existing job or paste a job description (not both).")
        if self.job_id is not None and any((self.job_title, self.company_name, self.location, self.application_url)):
            raise ValueError("Job details are taken from the saved job; only give them with a pasted description.")
        if self.job_description is not None and not self.job_title:
            raise ValueError("Give the job title for a pasted job description.")
        return self


class ApplicationUpdate(BaseModel):
    """Fields to change. Send ``null`` to clear an optional field (or unlink a resume or ATS analysis)."""

    model_config = ConfigDict(extra="forbid")

    resume_id: uuid.UUID | None = None
    ats_analysis_id: uuid.UUID | None = None
    notes: Notes = None
    next_step: SingleLine200 = None
    next_step_at: datetime | None = None
    applied_at: datetime | None = None
    # Only for pasted descriptions: a saved job's details come from the job.
    job_title: SingleLine300 = None
    company_name: SingleLine200 = None
    location: SingleLine200 = None
    application_url: Url = None
    job_description: str | None = Field(default=None, max_length=100_000)

    @model_validator(mode="after")
    def _something(self) -> "ApplicationUpdate":
        if not self.model_fields_set:
            raise ValueError("Nothing to update.")
        if "job_title" in self.model_fields_set and not self.job_title:
            raise ValueError("The job title cannot be empty.")
        if "job_description" in self.model_fields_set and self.job_description is None:
            raise ValueError("The job description cannot be removed.")
        return self


JOB_DETAIL_FIELDS = frozenset({"job_title", "company_name", "location", "application_url", "job_description"})


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatusValue
    note: Annotated[str | None, Field(max_length=MAX_EVENT_NOTE_CHARS), AfterValidator(_multiline)] = None
    occurred_at: datetime | None = Field(default=None, description="When it happened (defaults to now)")


class ApplicationListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: list[ApplicationStatusValue] = Field(default_factory=list, max_length=7)
    q: Annotated[str | None, Field(max_length=100), AfterValidator(_single_line)] = None
    sort: SortValue = "updated"
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=50)


class StatusEventRead(BaseModel):
    id: uuid.UUID
    from_status: ApplicationStatusValue | None
    to_status: ApplicationStatusValue
    note: str | None
    occurred_at: datetime
    created_at: datetime


class LinkedResumeRead(BaseModel):
    id: uuid.UUID
    original_filename: str
    processing_status: str


class LinkedAtsRead(BaseModel):
    id: uuid.UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    resume_id: uuid.UUID
    overall_score: float | None
    label: Literal["strong", "good", "fair", "low"] | None
    created_at: datetime
    linked: bool = Field(description="True for the analysis linked to this application")


class ApplicationSummary(BaseModel):
    id: uuid.UUID
    status: ApplicationStatusValue
    source_type: SourceType
    job_id: uuid.UUID | None
    job_available: bool = Field(description="False when the saved job was removed or is no longer active")
    job_title: str
    company_name: str | None
    location: str | None
    application_url: str | None
    resume: LinkedResumeRead | None
    ats_analysis_id: uuid.UUID | None
    ats_score: float | None
    ats_label: Literal["strong", "good", "fair", "low"] | None
    status_changed_at: datetime
    applied_at: datetime | None
    next_step: str | None
    next_step_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ApplicationList(BaseModel):
    items: list[ApplicationSummary]
    page: int
    page_size: int
    total: int
    total_pages: int
    counts: dict[ApplicationStatusValue, int] = Field(description="All of the user's applications per status")


class ApplicationDetail(ApplicationSummary):
    job_description: str | None = Field(description="The pasted description (custom applications only)")
    notes: str | None
    events: list[StatusEventRead] = Field(description="Status history, most recently recorded first")
    ats_analyses: list[LinkedAtsRead] = Field(description="ATS analyses of this job or linked to this application")


class ApplicationCreated(BaseModel):
    application: ApplicationDetail
    created: bool = Field(description="False when this job was already tracked: the existing application is returned")
