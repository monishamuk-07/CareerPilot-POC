"""Candidate profile: merge AI-extracted values with the user's own corrections."""

import logging
import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.candidate_profile import CandidateProfile
from app.models.resume import Resume
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User
from app.repositories.candidate_profile_repository import CandidateProfileRepository
from app.repositories.resume_repository import ResumeRepository
from app.schemas.profile import (
    PersonalInfoRead,
    ProfileField,
    ProfileRead,
    ProfileUpdate,
    SkillsRead,
    SourceResumeRead,
    SummaryRead,
    TotalExperienceRead,
)
from app.schemas.resume_extraction import (
    EXTRACTION_SCHEMA_VERSION,
    PERSONAL_FIELDS,
    SKILL_CATEGORIES,
    SUMMARY_FIELDS,
    CandidateProfileData,
    Certification,
    Education,
    Project,
    WorkExperience,
    upgrade_profile_data,
)
from app.services.experience import total_experience

logger = logging.getLogger(__name__)

_ITEM_MODELS: dict[str, type] = {
    "work_experience": WorkExperience,
    "education": Education,
    "projects": Project,
    "certifications": Certification,
}


def _is_empty(value: Any) -> bool:
    return value is None or value == [] or value == ""


def _load_ai_data(extraction: ResumeExtraction | None) -> CandidateProfileData:
    if extraction is None:
        return CandidateProfileData()
    try:
        return upgrade_profile_data(extraction.schema_version, extraction.data)
    except (ValueError, ValidationError):
        logger.error("Stored extraction could not be read: resume_id=%s", extraction.resume_id)
        return CandidateProfileData()


def _override_value(path: str, raw: Any) -> Any:
    """Re-validate a stored override so old or damaged values cannot break the response."""
    model = _ITEM_MODELS.get(path)
    if model is None:
        return raw
    items = []
    for item in raw or []:
        try:
            items.append(model.model_validate(item))  # type: ignore[attr-defined]
        except ValidationError:
            continue
    return items


class ProfileService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._profiles = CandidateProfileRepository(db)
        self._resumes = ResumeRepository(db)

    # ------------------------------------------------------------------ pipeline hooks
    def attach_extraction(self, resume: Resume) -> CandidateProfile:
        """Make ``resume`` the AI source unless the profile already uses a newer upload.

        User overrides are never modified here.
        """
        profile = self._get_or_create(resume.user_id)
        current = profile.source_resume
        if current is None or (current.created_at, str(current.id)) <= (resume.created_at, str(resume.id)):
            profile.source_resume_id = resume.id
            profile.schema_version = EXTRACTION_SCHEMA_VERSION
        self._db.flush()
        return profile

    def detach_resume(self, user_id: uuid.UUID, resume_id: uuid.UUID) -> None:
        """Called before a resume is deleted: fall back to the newest remaining extraction."""
        profile = self._profiles.get_for_user(user_id)
        if profile is None or profile.source_resume_id != resume_id:
            return
        replacement = self._resumes.latest_extracted_resume(user_id, exclude=resume_id)
        profile.source_resume_id = replacement.id if replacement else None
        self._db.flush()

    # ------------------------------------------------------------------ user operations
    def get_profile(self, user: User) -> ProfileRead:
        profile = self._profiles.get_for_user(user.id)
        return self._build(profile)

    def update_profile(self, user: User, changes: ProfileUpdate) -> ProfileRead:
        profile = self._get_or_create(user.id)
        overrides = dict(profile.user_overrides or {})
        for path in changes.reset:
            overrides.pop(path, None)
        overrides.update(changes.overrides())
        profile.user_overrides = overrides  # reassign so the JSON change is persisted
        profile.schema_version = EXTRACTION_SCHEMA_VERSION
        self._db.commit()
        self._db.refresh(profile)
        logger.info("Candidate profile updated: user_id=%s fields=%s", user.id, len(overrides))
        return self._build(profile)

    # ------------------------------------------------------------------ helpers
    def _get_or_create(self, user_id: uuid.UUID) -> CandidateProfile:
        profile = self._profiles.get_for_user(user_id)
        if profile is not None:
            return profile
        try:
            with self._db.begin_nested():
                profile = self._profiles.add(
                    CandidateProfile(
                        user_id=user_id, schema_version=EXTRACTION_SCHEMA_VERSION, user_overrides={}
                    )
                )
        except IntegrityError:  # created concurrently by another request or task
            profile = self._profiles.get_for_user(user_id)
            if profile is None:
                raise
        return profile

    def _build(self, profile: CandidateProfile | None) -> ProfileRead:
        source = profile.source_resume if profile else None
        extraction = (
            self._resumes.get_extraction_for_user(source.id, profile.user_id) if source and profile else None
        )
        ai = _load_ai_data(extraction)
        overrides: dict[str, Any] = dict(profile.user_overrides or {}) if profile else {}

        def field(path: str, ai_value: Any) -> dict[str, Any]:
            if path in overrides:
                return {"value": _override_value(path, overrides[path]), "source": "user", "ai_value": ai_value}
            return {"value": ai_value, "source": "missing" if _is_empty(ai_value) else "ai", "ai_value": ai_value}

        personal = {name: field(f"personal.{name}", getattr(ai.personal, name)) for name in PERSONAL_FIELDS}
        summary = {name: field(f"summary.{name}", getattr(ai.summary, name)) for name in SUMMARY_FIELDS}
        skills = {name: field(f"skills.{name}", getattr(ai.skills, name)) for name in SKILL_CATEGORIES}
        work = ProfileField[list[WorkExperience]].model_validate(field("work_experience", ai.work_experience))
        experience = total_experience(work.value)

        return ProfileRead(
            schema_version=EXTRACTION_SCHEMA_VERSION,
            has_profile=profile is not None and (extraction is not None or bool(overrides)),
            source_resume=SourceResumeRead(
                id=source.id,
                original_filename=source.original_filename,
                processing_status=source.processing_status,
                processed_at=source.processed_at,
            )
            if source
            else None,
            review_required=bool(extraction and extraction.needs_review),
            warnings=list(extraction.warnings) if extraction else [],
            personal=PersonalInfoRead.model_validate(personal),
            summary=SummaryRead.model_validate(summary),
            total_experience=TotalExperienceRead(
                years=experience.years, months=experience.months, basis=experience.basis
            )
            if experience
            else None,
            skills=SkillsRead.model_validate(skills),
            work_experience=work,
            education=field("education", ai.education),  # type: ignore[arg-type]
            projects=field("projects", ai.projects),  # type: ignore[arg-type]
            certifications=field("certifications", ai.certifications),  # type: ignore[arg-type]
            achievements=field("achievements", ai.achievements),  # type: ignore[arg-type]
            updated_at=_latest(profile.updated_at if profile else None, extraction.updated_at if extraction else None),
        )


def _latest(*values: datetime | None) -> datetime | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None
