"""Validated shapes for the ATS analyzer: structured job requirements and AI output.

* ``JDRequirements`` is what the job-description analyzer produces and what is
  stored with every analysis (versioned with ``schema_version``).
* ``LLMJDEnrichment`` and ``LLMSuggestions`` are the JSON objects requested from
  a language model. Model output is parsed into them and rejected when invalid;
  every accepted item is then checked against the source text (see ``app.ats.ai``).
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

JD_SCHEMA_VERSION = "1.1"

Importance = Literal["required", "preferred"]
Origin = Literal["rule", "ai"]
EducationLevel = Literal["doctorate", "master", "bachelor", "associate", "diploma", "degree"]
RecommendationCategory = Literal[
    "summary", "skills", "experience", "projects", "keywords", "section_organization", "formatting"
]
RECOMMENDATION_CATEGORIES: tuple[str, ...] = (
    "summary", "skills", "experience", "projects", "keywords", "section_organization", "formatting"
)


def _short_text(max_length: int) -> Any:
    def _clean(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("Expected text")
        text = " ".join(str(value).split())
        if not text or text.lower() in {"null", "none", "n/a", "na", "-", "unknown"}:
            return None
        return text[:max_length]

    return BeforeValidator(_clean)


def _text_list(max_items: int, max_length: int) -> Any:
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
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                result.append(text[:max_length])
        return result[:max_items]

    return BeforeValidator(_clean)


ShortText = Annotated[str | None, _short_text(200)]
LongText = Annotated[str | None, _short_text(1500)]
TermList = Annotated[list[str], _text_list(60, 100)]
LineList = Annotated[list[str], _text_list(25, 400)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# --------------------------------------------------------------------------- job requirements
class DomainTerm(_Model):
    term: str = Field(min_length=1, max_length=100)
    importance: Importance
    origin: Origin = "rule"


class ExperienceRequirement(_Model):
    min_years: int | None = Field(default=None, ge=0, le=40)
    max_years: int | None = Field(default=None, ge=0, le=40)

    @model_validator(mode="after")
    def _ordered(self) -> "ExperienceRequirement":
        if self.min_years is not None and self.max_years is not None and self.max_years < self.min_years:
            self.max_years = None
        return self


class EducationRequirement(_Model):
    level: EducationLevel
    text: str = Field(min_length=1, max_length=300)
    importance: Importance
    allows_equivalent_experience: bool = False


class JDRequirements(_Model):
    """Structured requirements of one job description. Only stated requirements appear here."""

    schema_version: str = JD_SCHEMA_VERSION
    job_title: str | None = None
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    # Every recognised technical skill mentioned anywhere (superset of the two lists above).
    technical_keywords: list[str] = Field(default_factory=list)
    programming_languages: list[str] = Field(default_factory=list)
    tools_and_frameworks: list[str] = Field(default_factory=list)
    domain_terms: list[DomainTerm] = Field(default_factory=list)
    experience: ExperienceRequirement | None = None
    education: list[EducationRequirement] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    # Skills the job accepts as alternatives ("Snowflake or BigQuery"): each group is one requirement.
    alternatives: list[list[str]] = Field(default_factory=list)
    description_is_snippet: bool = False
    ai_enriched: bool = False
    # Requirements added by the optional AI step (each one quoted from the job description).
    ai_additions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @property
    def required_keywords(self) -> list[str]:
        return self.required_skills + [item.term for item in self.domain_terms if item.importance == "required"]

    @property
    def preferred_keywords(self) -> list[str]:
        return self.preferred_skills + [item.term for item in self.domain_terms if item.importance == "preferred"]

    @property
    def is_empty(self) -> bool:
        return not (
            self.technical_keywords or self.domain_terms or self.responsibilities or self.experience or self.education
        )


# --------------------------------------------------------------------------- model output: JD enrichment
class LLMRequirementItem(_Model):
    term: Annotated[str | None, _short_text(100)] = None
    importance: Importance
    evidence: Annotated[str | None, _short_text(400)] = Field(
        default=None, description="The exact sentence or bullet from the job description that states it"
    )


class LLMJDEnrichment(_Model):
    """Requested from the model: requirements it can quote from the job description."""

    skills: Annotated[list[LLMRequirementItem], Field(max_length=60)] = Field(default_factory=list)
    domain_terms: Annotated[list[LLMRequirementItem], Field(max_length=40)] = Field(default_factory=list)
    responsibilities: LineList = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _nulls_are_empty(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = {name: ([] if value is None else value) for name, value in data.items()}
        return data


# --------------------------------------------------------------------------- model output: suggestions
class LLMSuggestion(_Model):
    category: RecommendationCategory
    current_content: LongText = Field(
        default=None, description="Exact text copied from the resume that the suggestion is about, or null"
    )
    issue: Annotated[str | None, _short_text(500)] = None
    suggestion: Annotated[str | None, _short_text(1500)] = None
    reason: Annotated[str | None, _short_text(600)] = None
    related_requirement: ShortText = None
    requires_user_verification: bool = True


class LLMSuggestions(_Model):
    suggestions: Annotated[list[LLMSuggestion], Field(max_length=20)] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _null_is_empty(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("suggestions") is None:
            data = {**data, "suggestions": []}
        return data


class Recommendation(_Model):
    """One improvement suggestion, as stored and returned."""

    category: RecommendationCategory
    origin: Origin
    current_content: str | None = None
    issue: str
    suggestion: str
    reason: str
    related_requirement: str | None = None
    requires_verification: bool
