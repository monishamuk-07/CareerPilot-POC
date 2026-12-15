"""Generated drafts of an application: requests and responses (Phase 7).

Drafts are suggestions for the user to review, edit and send themselves.
CareerPilot never sends messages or submits applications.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.copilot.schemas import GenerationOptions
from app.schemas.application import _multiline

DocumentKindValue = Literal["cover_letter", "outreach_linkedin", "outreach_email", "interview_prep"]
DocumentStatusValue = Literal["queued", "running", "succeeded", "failed"]
StaleReason = Literal["profile_changed", "job_changed", "job_removed"]
ExportFormat = Literal["txt", "docx", "pdf"]
MAX_EDITED_CHARS = 20_000


class DocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: DocumentKindValue
    options: GenerationOptions = Field(default_factory=GenerationOptions)


class DocumentEdit(BaseModel):
    """Your own version of the draft text. ``null`` discards your edits and shows the generated text again."""

    model_config = ConfigDict(extra="forbid")

    edited_text: Annotated[str | None, Field(max_length=MAX_EDITED_CHARS), AfterValidator(_multiline)]


class DocumentListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: DocumentKindValue | None = None


class DocumentSummary(BaseModel):
    id: uuid.UUID
    application_id: uuid.UUID
    kind: DocumentKindValue
    version: int
    status: DocumentStatusValue
    method: Literal["ai", "rules"] | None = Field(description="ai: written by the AI and checked; rules: rule-based")
    is_edited: bool
    is_stale: bool
    stale_reasons: list[StaleReason]
    is_stalled: bool = Field(description="Queued or running for much longer than expected")
    can_retry: bool
    error_code: str | None
    error_message: str | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class DocumentRead(DocumentSummary):
    options: GenerationOptions
    content: dict[str, Any] | None = Field(description="Validated structure: each sentence with the facts it uses")
    facts: dict[str, str] = Field(description="The profile facts the draft cites, by id")
    generated_text: str | None = Field(description="The checked draft with your name and the recipient filled in")
    edited_text: str | None
    text: str | None = Field(description="What to use: your edited text if any, otherwise the generated text")
    validation: dict[str, Any] | None = Field(description="How many statements were kept or rejected, and why")
    needs_input: bool = Field(description="The draft contains placeholders such as [number] to fill in")
    source_resume: str | None
    review_required: bool = Field(description="Your profile was flagged for review when the draft was written")
    llm_model: str | None
    edited_at: datetime | None


class DocumentList(BaseModel):
    items: list[DocumentSummary] = Field(description="Newest first")


class DocumentAccepted(BaseModel):
    document: DocumentRead
    created: bool = Field(description="False when a draft of this kind was already being generated")
    mode: Literal["celery", "inline"]
