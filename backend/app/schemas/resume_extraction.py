"""Versioned schemas for structured resume data.

Two shapes share the same building blocks:

* ``LLMResumeExtraction``: what the model is asked to return. It deliberately
  has no email, phone, or URL fields: those are found locally with
  deterministic patterns and redacted before any text is sent to a provider.
* ``CandidateProfileData``: the validated, grounded result that is stored.

Every stored document carries ``schema_version``. When the shape changes, bump
the version and add an upgrade step to ``upgrade_profile_data`` so older rows
remain readable.
"""

import calendar
import re
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    model_validator,
)

EXTRACTION_SCHEMA_VERSION = "1.0"

MIN_YEAR, MAX_YEAR = 1950, 2100
PRESENT = "present"
_PRESENT_WORDS = {
    "present", "current", "currently", "now", "today", "ongoing", "till date", "to date",
    "till now", "until now", "to present",
}
_MONTHS: dict[str, int] = {}
for _number in range(1, 13):
    _MONTHS[calendar.month_name[_number].lower()] = _number
    _MONTHS[calendar.month_abbr[_number].lower()] = _number
_MONTHS["sept"] = 9


# --------------------------------------------------------------------------- string helpers
def _clean_optional_str(max_length: int) -> Any:
    def _clean(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("Expected text")
        text = " ".join(str(value).split())
        if not text or text.lower() in {"null", "none", "n/a", "na", "not specified", "unknown", "-"}:
            return None
        if len(text) > max_length:
            raise ValueError(f"Text is longer than {max_length} characters")
        return text

    return BeforeValidator(_clean)


def _clean_str_list(max_items: int, max_length: int) -> Any:
    def _clean(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            raise ValueError("Expected a list of text values")
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            if item is None:
                continue
            if isinstance(item, bool) or not isinstance(item, (str, int, float)):
                raise ValueError("Expected a list of text values")
            text = " ".join(str(item).split()).strip(" -•")
            if not text:
                continue
            if len(text) > max_length:
                raise ValueError(f"An item is longer than {max_length} characters")
            key = text.casefold()
            if key not in seen:
                seen.add(key)
                result.append(text)
        if len(result) > max_items:
            raise ValueError(f"At most {max_items} items are allowed")
        return result

    return BeforeValidator(_clean)


OptionalShort = Annotated[str | None, _clean_optional_str(200)]
OptionalMedium = Annotated[str | None, _clean_optional_str(500)]
OptionalLong = Annotated[str | None, _clean_optional_str(4000)]
SkillList = Annotated[list[str], _clean_str_list(100, 100)]
BulletList = Annotated[list[str], _clean_str_list(40, 1000)]


# --------------------------------------------------------------------------- dates
def normalize_partial_date(value: Any, *, allow_present: bool) -> str | None:
    """Normalise a resume date to ``YYYY``, ``YYYY-MM``, or ``present``.

    Unrecognised text returns None (it is not guessed). Non-text values raise.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("Expected a date")
    if isinstance(value, int):
        if MIN_YEAR <= value <= MAX_YEAR:
            return f"{value:04d}"
        return None
    if not isinstance(value, str):
        raise ValueError("Expected a date")

    text = " ".join(value.lower().replace(",", " ").split()).strip(" .")
    if not text:
        return None
    if text in _PRESENT_WORDS:
        return PRESENT if allow_present else None

    def _ym(year: int, month: int | None) -> str | None:
        if not MIN_YEAR <= year <= MAX_YEAR:
            return None
        if month is None:
            return f"{year:04d}"
        if not 1 <= month <= 12:
            return None
        return f"{year:04d}-{month:02d}"

    if match := re.fullmatch(r"(\d{4})", text):
        return _ym(int(match[1]), None)
    if match := re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?(?:t.*)?", text):
        return _ym(int(match[1]), int(match[2]))
    if match := re.fullmatch(r"(?:\d{1,2}[-/.])?(\d{1,2})[-/.](\d{4})", text):
        return _ym(int(match[2]), int(match[1]))
    if match := re.fullmatch(r"([a-z]{3,9})\.?\s*'?(\d{4})", text):
        month = _MONTHS.get(match[1])
        return _ym(int(match[2]), month) if month else None
    if match := re.fullmatch(r"(\d{4})\s+([a-z]{3,9})\.?", text):
        month = _MONTHS.get(match[2])
        return _ym(int(match[1]), month) if month else None
    return None


def _start_date(value: Any) -> str | None:
    return normalize_partial_date(value, allow_present=False)


def _end_date(value: Any) -> str | None:
    return normalize_partial_date(value, allow_present=True)


def _year(value: Any) -> int | None:
    """Accept 2021, "2021", or text with exactly one year ("Expected May 2021")."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("Expected a year")
    if isinstance(value, int):
        return value if MIN_YEAR <= value <= MAX_YEAR else None
    if not isinstance(value, str):
        raise ValueError("Expected a year")
    years = set(re.findall(r"(?<!\d)(\d{4})(?!\d)", value))
    if len(years) != 1:
        return None
    year = int(years.pop())
    return year if MIN_YEAR <= year <= MAX_YEAR else None


StartDate = Annotated[str | None, BeforeValidator(_start_date)]
EndDate = Annotated[str | None, BeforeValidator(_end_date)]
Year = Annotated[int | None, BeforeValidator(_year)]


# --------------------------------------------------------------------------- URLs and contact
def normalize_url(value: str, *, required_host: str | None = None) -> str:
    """Return a canonical http(s) URL or raise ValueError."""
    text = value.strip()
    if not text or len(text) > 300 or any(ch.isspace() for ch in text):
        raise ValueError("Enter a valid web address")
    if not re.match(r"^https?://", text, re.I):
        text = f"https://{text}"
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in {"http", "https"} or "." not in host or parts.username or parts.password:
        raise ValueError("Enter a valid web address")
    if required_host and not (host == required_host or host.endswith(f".{required_host}")):
        raise ValueError(f"Enter a {required_host} address")
    return text


def _optional_url(required_host: str | None = None) -> Any:
    def _check(value: str | None) -> str | None:
        return None if value is None else normalize_url(value, required_host=required_host)

    return AfterValidator(_check)


_PHONE_ALLOWED = re.compile(r"^[+\d\s().\-/]{5,40}$")


def _check_phone(value: str | None) -> str | None:
    if value is None:
        return None
    digits = re.sub(r"\D", "", value)
    if not _PHONE_ALLOWED.fullmatch(value) or not 7 <= len(digits) <= 15:
        raise ValueError("Enter a valid phone number")
    return value


def _lower_email(value: str | None) -> str | None:
    return None if value is None else value.strip().lower()


# --------------------------------------------------------------------------- sections
class _Section(BaseModel):
    # Model output often carries extra keys; they are ignored, never stored.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class SkillSet(_Section):
    programming_languages: SkillList = Field(default_factory=list)
    frameworks: SkillList = Field(default_factory=list)
    ai_ml: SkillList = Field(default_factory=list, description="AI / machine-learning skills")
    databases: SkillList = Field(default_factory=list)
    cloud_devops: SkillList = Field(default_factory=list, description="Cloud and DevOps")
    tools_platforms: SkillList = Field(default_factory=list, description="Tools and platforms")
    other: SkillList = Field(default_factory=list, description="Other technical skills")

    def is_empty(self) -> bool:
        return not any(getattr(self, name) for name in SKILL_CATEGORIES)


SKILL_CATEGORIES: tuple[str, ...] = tuple(SkillSet.model_fields)


class WorkExperience(_Section):
    company: OptionalShort = None
    job_title: OptionalShort = None
    employment_type: OptionalShort = Field(default=None, description="Only if stated, e.g. Full-time, Internship")
    location: OptionalShort = None
    start_date: StartDate = Field(default=None, description="YYYY-MM or YYYY")
    end_date: EndDate = Field(default=None, description="YYYY-MM, YYYY, or 'present'")
    is_current: bool = False
    responsibilities: BulletList = Field(default_factory=list)
    achievements: BulletList = Field(default_factory=list)
    technologies: SkillList = Field(default_factory=list)

    @model_validator(mode="after")
    def _present_means_current(self) -> "WorkExperience":
        if self.end_date == PRESENT:
            self.end_date = None
            self.is_current = True
        if self.is_current:
            self.end_date = None
        return self


class Education(_Section):
    institution: OptionalShort = None
    degree: OptionalShort = None
    specialization: OptionalShort = None
    start_year: Year = None
    graduation_year: Year = None
    grade: Annotated[str | None, _clean_optional_str(50)] = Field(
        default=None, description="Grade, GPA, CGPA, or percentage exactly as written"
    )


class Project(_Section):
    name: OptionalShort = None
    description: OptionalLong = None
    technologies: SkillList = Field(default_factory=list)
    contributions: BulletList = Field(default_factory=list)
    results: BulletList = Field(
        default_factory=list, description="Outcomes and metrics only when explicitly stated"
    )


class Certification(_Section):
    name: OptionalShort = None
    issuer: OptionalShort = None
    date: EndDate = None

    @model_validator(mode="after")
    def _no_present(self) -> "Certification":
        if self.date == PRESENT:
            self.date = None
        return self


class LLMResumeExtraction(_Section):
    """The JSON object requested from the model (contact details are excluded)."""

    full_name: OptionalShort = None
    location: OptionalShort = None
    headline: OptionalShort = Field(default=None, description="Professional headline as written")
    summary: OptionalLong = Field(default=None, description="Professional summary as written")
    skills: SkillSet = Field(default_factory=SkillSet)
    work_experience: Annotated[list[WorkExperience], Field(max_length=40)] = Field(default_factory=list)
    education: Annotated[list[Education], Field(max_length=20)] = Field(default_factory=list)
    projects: Annotated[list[Project], Field(max_length=40)] = Field(default_factory=list)
    certifications: Annotated[list[Certification], Field(max_length=60)] = Field(default_factory=list)
    achievements: BulletList = Field(default_factory=list, description="Achievements and awards")

    @model_validator(mode="before")
    @classmethod
    def _null_collections_are_empty(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            for key in ("work_experience", "education", "projects", "certifications"):
                if data.get(key) is None and key in data:
                    data[key] = []
            if data.get("skills") is None and "skills" in data:
                data["skills"] = {}
        return data


class PersonalInfo(_Section):
    full_name: OptionalShort = None
    email: Annotated[EmailStr | None, AfterValidator(_lower_email)] = None
    phone: Annotated[str | None, _clean_optional_str(40), AfterValidator(_check_phone)] = None
    location: OptionalShort = None
    linkedin_url: Annotated[str | None, _clean_optional_str(300), _optional_url("linkedin.com")] = None
    github_url: Annotated[str | None, _clean_optional_str(300), _optional_url("github.com")] = None
    portfolio_url: Annotated[str | None, _clean_optional_str(300), _optional_url()] = None


PERSONAL_FIELDS: tuple[str, ...] = tuple(PersonalInfo.model_fields)


class ProfessionalSummary(_Section):
    headline: OptionalShort = None
    summary: OptionalLong = None


SUMMARY_FIELDS: tuple[str, ...] = tuple(ProfessionalSummary.model_fields)


class CandidateProfileData(_Section):
    """Validated structured resume data, as stored for each processed resume."""

    schema_version: str = EXTRACTION_SCHEMA_VERSION
    personal: PersonalInfo = Field(default_factory=PersonalInfo)
    summary: ProfessionalSummary = Field(default_factory=ProfessionalSummary)
    skills: SkillSet = Field(default_factory=SkillSet)
    work_experience: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)


LIST_SECTIONS: tuple[str, ...] = (
    "work_experience",
    "education",
    "projects",
    "certifications",
    "achievements",
)


def upgrade_profile_data(schema_version: str | None, data: dict[str, Any] | None) -> CandidateProfileData:
    """Read stored data written by any known schema version.

    Unknown (future) versions raise ValueError rather than being misread.
    """
    if not data:
        return CandidateProfileData()
    if schema_version == EXTRACTION_SCHEMA_VERSION:
        return CandidateProfileData.model_validate(data)
    raise ValueError(f"Unsupported extraction schema version: {schema_version}")


def llm_json_schema() -> dict[str, Any]:
    """JSON schema sent to providers that support schema-constrained output."""
    return LLMResumeExtraction.model_json_schema()
