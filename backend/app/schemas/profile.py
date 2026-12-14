"""Candidate profile read/update schemas with per-field provenance.

Every field reports where its value comes from:

* ``ai``: extracted from the source resume by the AI pipeline,
* ``user``: entered or confirmed by the user (an override),
* ``missing``: no value from either.

``ai_value`` always carries the AI's value, so the UI can offer
"use AI version" next to a user override.
"""

import uuid
from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.resume_extraction import (
    LIST_SECTIONS,
    PERSONAL_FIELDS,
    SKILL_CATEGORIES,
    SUMMARY_FIELDS,
    BulletList,
    Certification,
    Education,
    PersonalInfo,
    ProfessionalSummary,
    Project,
    SkillSet,
    WorkExperience,
)

T = TypeVar("T")
Source = Literal["ai", "user", "missing"]

# Every editable field path. Overrides are stored under these keys.
FIELD_PATHS: tuple[str, ...] = (
    *(f"personal.{name}" for name in PERSONAL_FIELDS),
    *(f"summary.{name}" for name in SUMMARY_FIELDS),
    *(f"skills.{name}" for name in SKILL_CATEGORIES),
    *LIST_SECTIONS,
)
FieldPath = Literal[FIELD_PATHS]  # type: ignore[valid-type]


class ProfileField(BaseModel, Generic[T]):
    value: T
    source: Source
    ai_value: T


class PersonalInfoRead(BaseModel):
    full_name: ProfileField[str | None]
    email: ProfileField[str | None]
    phone: ProfileField[str | None]
    location: ProfileField[str | None]
    linkedin_url: ProfileField[str | None]
    github_url: ProfileField[str | None]
    portfolio_url: ProfileField[str | None]


class SummaryRead(BaseModel):
    headline: ProfileField[str | None]
    summary: ProfileField[str | None]


class SkillsRead(BaseModel):
    programming_languages: ProfileField[list[str]]
    frameworks: ProfileField[list[str]]
    ai_ml: ProfileField[list[str]]
    databases: ProfileField[list[str]]
    cloud_devops: ProfileField[list[str]]
    tools_platforms: ProfileField[list[str]]
    other: ProfileField[list[str]]


class TotalExperienceRead(BaseModel):
    years: float
    months: int
    basis: str


class SourceResumeRead(BaseModel):
    id: uuid.UUID
    original_filename: str
    processing_status: str
    processed_at: datetime | None


class ProfileRead(BaseModel):
    schema_version: str
    has_profile: bool
    source_resume: SourceResumeRead | None
    review_required: bool
    warnings: list[str]
    personal: PersonalInfoRead
    summary: SummaryRead
    total_experience: TotalExperienceRead | None
    skills: SkillsRead
    work_experience: ProfileField[list[WorkExperience]]
    education: ProfileField[list[Education]]
    projects: ProfileField[list[Project]]
    certifications: ProfileField[list[Certification]]
    achievements: ProfileField[list[str]]
    updated_at: datetime | None


# ------------------------------------------------------------------ update (user input)
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PersonalInfoUpdate(PersonalInfo):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SummaryUpdate(ProfessionalSummary):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SkillsUpdate(SkillSet):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class WorkExperienceInput(WorkExperience):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EducationInput(Education):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectInput(Project):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CertificationInput(Certification):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProfileUpdate(_Strict):
    """User corrections. Only the fields that are sent change.

    Sending a field records the value as user-confirmed (``null`` or ``[]``
    confirms "none"). Listing a path in ``reset`` removes the user's value so
    the AI value shows again. ``user_id`` and similar fields do not exist here:
    the profile always belongs to the signed-in user.
    """

    personal: PersonalInfoUpdate | None = None
    summary: SummaryUpdate | None = None
    skills: SkillsUpdate | None = None
    work_experience: list[WorkExperienceInput] | None = Field(default=None, max_length=40)
    education: list[EducationInput] | None = Field(default=None, max_length=20)
    projects: list[ProjectInput] | None = Field(default=None, max_length=40)
    certifications: list[CertificationInput] | None = Field(default=None, max_length=60)
    achievements: BulletList | None = None
    reset: list[FieldPath] = Field(default_factory=list, max_length=len(FIELD_PATHS))  # type: ignore[valid-type]

    def overrides(self) -> dict[str, Any]:
        """Return the explicitly sent values keyed by field path, as JSON-ready data."""
        result: dict[str, Any] = {}
        for group in ("personal", "summary", "skills"):
            section = getattr(self, group)
            if group in self.model_fields_set and section is not None:
                dumped = section.model_dump(mode="json")
                for name in section.model_fields_set:
                    result[f"{group}.{name}"] = dumped[name]
        for name in LIST_SECTIONS:
            if name in self.model_fields_set:
                value = getattr(self, name)
                if value is None:
                    result[name] = []
                elif name == "achievements":
                    result[name] = list(value)
                else:
                    result[name] = [item.model_dump(mode="json") for item in value]
        return result

    @model_validator(mode="after")
    def _require_change(self) -> "ProfileUpdate":
        changes = self.overrides()
        if not changes and not self.reset:
            raise ValueError("Provide at least one field to update or reset")
        clash = set(changes) & set(self.reset)
        if clash:
            raise ValueError("A field cannot be updated and reset in the same request")
        return self
