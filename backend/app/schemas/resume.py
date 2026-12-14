"""Response schemas for resume endpoints.

Storage keys, storage paths, hashes, and extracted text are never part of a
response.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.resume_extraction import CandidateProfileData

ResumeStatusValue = Literal["uploaded", "processing", "completed", "failed", "needs_review"]


class ResumeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    file_type: Literal["pdf", "docx"]
    file_size: int
    page_count: int | None
    processing_status: ResumeStatusValue
    error_code: str | None
    extraction_error: str | None
    can_retry: bool
    has_extraction: bool
    is_profile_source: bool
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None


class ResumeList(BaseModel):
    items: list[ResumeRead]
    total: int


class ResumeStatusRead(BaseModel):
    id: uuid.UUID
    processing_status: ResumeStatusValue
    error_code: str | None
    extraction_error: str | None
    can_retry: bool
    has_extraction: bool
    is_stalled: bool
    updated_at: datetime
    processed_at: datetime | None


class ResumeExtractionRead(BaseModel):
    """The AI's view of one resume (before any user edits)."""

    resume_id: uuid.UUID
    schema_version: str
    needs_review: bool
    warnings: list[str]
    data: CandidateProfileData
    total_experience_years: float | None
    created_at: datetime


class UploadPolicyRead(BaseModel):
    max_upload_bytes: int
    max_pages: int
    accepted_extensions: list[str]
    accepted_mime_types: list[str]
    ai_extraction_enabled: bool
