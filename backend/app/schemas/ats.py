"""ATS analyzer requests and responses.

The score is an "ATS compatibility estimate": CareerPilot's own, transparent
assessment of how well a resume's text covers a job description. It is not a
score from any employer's applicant tracking system.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.ats.schemas import JDRequirements, RecommendationCategory
from app.schemas.match import RelevantRole

AtsStatusValue = Literal["queued", "running", "succeeded", "failed"]
SourceType = Literal["job", "custom"]
Label = Literal["strong", "good", "fair", "low"]
StaleReason = Literal["resume_changed", "job_changed", "job_removed", "scoring_changed"]
ComponentName = Literal["keywords", "skills", "experience", "relevance", "structure"]
AIStatus = Literal["disabled", "succeeded", "partial", "failed"]


def _single_line(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    return text or None


class AnalyzeRequest(BaseModel):
    """Exactly one of ``job_id`` (an existing job) or ``job_description`` (pasted text)."""

    model_config = ConfigDict(extra="forbid")

    resume_id: uuid.UUID
    job_id: uuid.UUID | None = None
    # Length is checked against ATS_JD_MIN_CHARS / ATS_JD_MAX_CHARS by the service; this is a hard cap.
    job_description: str | None = Field(default=None, max_length=100_000)
    job_title: Annotated[str | None, Field(max_length=300), AfterValidator(_single_line)] = None
    company_name: Annotated[str | None, Field(max_length=200), AfterValidator(_single_line)] = None

    @model_validator(mode="after")
    def _one_source(self) -> "AnalyzeRequest":
        if (self.job_id is None) == (self.job_description is None):
            raise ValueError("Choose an existing job or paste a job description (not both).")
        if self.job_id is not None and (self.job_title or self.company_name):
            raise ValueError("job_title and company_name are only used with a pasted job description.")
        return self


class AnalysisListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resume_id: uuid.UUID | None = None
    status: list[AtsStatusValue] = Field(default_factory=list, max_length=4)
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=50)


class AnalysisSummary(BaseModel):
    id: uuid.UUID
    status: AtsStatusValue
    source_type: SourceType
    resume_id: uuid.UUID
    resume_filename: str
    job_id: uuid.UUID | None
    job_title: str | None
    company_name: str | None
    overall_score: float | None = Field(description="ATS compatibility estimate, 0-100 (null until it succeeds)")
    label: Label | None
    error_code: str | None
    error_message: str | None
    is_stale: bool
    stale_reasons: list[StaleReason]
    is_stalled: bool = Field(description="Queued or running for much longer than expected")
    can_retry: bool
    ai_status: AIStatus | None
    attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AnalysisList(BaseModel):
    items: list[AnalysisSummary]
    page: int
    page_size: int
    total: int
    total_pages: int


class AnalyzeAccepted(BaseModel):
    analysis: AnalysisSummary
    created: bool = Field(description="False when an identical analysis was already queued or running")
    mode: Literal["celery", "inline"]


class ComponentRead(BaseModel):
    name: ComponentName
    score: float | None = Field(description="0-100, or null when the job description gives no basis for it")
    status: Literal["known", "unknown"]
    weight: float
    contribution: float = Field(description="Points this component adds to the overall estimate")
    explanation: list[str]


class KeywordRead(BaseModel):
    keyword: str
    kind: Literal["skill", "domain_term"]
    importance: Literal["required", "preferred", "mentioned"]
    match_type: Literal["exact", "synonym", "contextual", "missing"]
    credit: float
    sections: list[str]


class SkillRowRead(BaseModel):
    skill: str
    importance: Literal["required", "preferred", "mentioned"]
    evidence: Literal["demonstrated", "listed", "summary_only", "missing"]
    sections: list[str]


class SkillsRead(BaseModel):
    basis: Literal["required", "required_and_preferred", "preferred", "none"]
    rows: list[SkillRowRead]


class YearsRead(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["known", "unknown"]
    fit: str | None = None
    score: float | None = None
    required_min: int | None = None
    required_max: int | None = None
    candidate_min_years: float | None = None
    candidate_max_years: float | None = None
    undated_entries: int | None = None
    note: str | None = None


class EducationRead(BaseModel):
    status: Literal["meets", "below", "equivalent_possible", "missing", "unrecognised"]
    score: float | None
    required_level: str
    allows_equivalent_experience: bool


class ExperienceRead(BaseModel):
    years: YearsRead | None
    education: EducationRead | None
    relevant_roles: list[RelevantRole]


class ResponsibilityRead(BaseModel):
    responsibility: str
    status: Literal["covered", "partial", "missing"]
    overlap: float
    evidence: Literal["experience", "projects"] | None
    matched_terms: list[str]


class CheckRead(BaseModel):
    id: str
    label: str
    status: Literal["pass", "warning", "fail", "not_applicable"]
    message: str
    weight: float
    details: dict[str, Any]


class RecommendationRead(BaseModel):
    category: RecommendationCategory
    origin: Literal["rule", "ai"]
    current_content: str | None
    issue: str
    suggestion: str
    reason: str
    related_requirement: str | None
    requires_verification: bool


class AIStepRead(BaseModel):
    status: Literal["succeeded", "failed", "skipped"]
    code: str | None = None
    accepted: int = 0
    rejected: int = 0


class AIRead(BaseModel):
    status: AIStatus
    provider: str | None
    model: str | None
    jd_enrichment: AIStepRead | None
    suggestions: AIStepRead | None


class FormulaRead(BaseModel):
    weights: dict[str, float]
    unknown_component_score: float
    scoring_version: str
    description: str


class AnalysisDetail(AnalysisSummary):
    summary: list[str]
    components: list[ComponentRead]
    keywords: list[KeywordRead]
    matched_keywords: list[str]
    partial_keywords: list[str]
    missing_keywords: list[str]
    keyword_basis: Literal["required", "preferred", "mentioned", "none"]
    skills: SkillsRead
    experience: ExperienceRead
    responsibilities: list[ResponsibilityRead]
    structure_checks: list[CheckRead]
    recommendations: list[RecommendationRead]
    requirements: JDRequirements | None
    unknown_components: list[ComponentName]
    unknown_component_value: float | None
    data_completeness: float | None
    text_only: bool = Field(description="True when the resume had no AI extraction and only its text was analysed")
    ai: AIRead | None
    formula: FormulaRead
    limitations: list[str]
