"""Reject model output that the resume text does not support.

Schema validation proves the output has the right *shape*; grounding checks
that its *content* comes from the resume:

* Names, companies, institutions, skills, and other short facts must appear in
  the resume text (case-insensitive, whitespace- and punctuation-tolerant).
* Every number in a bullet, summary, or result (years, percentages, counts)
  must appear in the resume, so metrics cannot be invented.
* Free-text bullets must reuse most of their content words from the resume,
  which filters invented responsibilities and outcomes.

Unsupported values are removed (never "fixed"), and each removal produces a
warning. Warnings never include the removed value.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from app.schemas.resume_extraction import (
    SKILL_CATEGORIES,
    Certification,
    Education,
    LLMResumeExtraction,
    Project,
    SkillSet,
    WorkExperience,
)

_WS = re.compile(r"\s+")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_CONTENT_WORD = re.compile(r"[a-z][a-z0-9+#]{3,}")
# Words a model legitimately adds when tidying a bullet; they never count against it.
_GLUE_WORDS = frozenset(
    "with from that this into using used were have been their across within over under "
    "about also which while where when through than then them they these those such each "
    "other more most very well both including include includes based".split()
)
_MIN_BULLET_OVERLAP = 0.6


def _normalize(text: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()


def _numbers(text: str) -> set[str]:
    return {match.replace(",", "") for match in _NUMBER.findall(text)}


@dataclass
class GroundingResult:
    extraction: LLMResumeExtraction
    warnings: list[str] = field(default_factory=list)
    removed_count: int = 0


class SourceText:
    """The resume text, pre-normalised for repeated membership checks."""

    def __init__(self, text: str) -> None:
        self.norm = _normalize(text)
        self.alnum = _NON_ALNUM.sub("", self.norm)
        self.numbers = _numbers(self.norm)
        self.words = set(_CONTENT_WORD.findall(self.norm))

    def contains(self, value: str | None) -> bool:
        """True when ``value`` appears in the text (tolerating spacing and punctuation)."""
        if not value:
            return False
        norm = _normalize(value)
        alnum = _NON_ALNUM.sub("", norm)
        if not alnum:
            return False
        if len(alnum) <= 3:  # short tokens ("C", "Go", "R", "AWS") need word boundaries
            pattern = rf"(?<![a-z0-9]){re.escape(norm)}(?![a-z0-9])"
            return re.search(pattern, self.norm) is not None
        return norm in self.norm or alnum in self.alnum

    def numbers_supported(self, value: str) -> bool:
        return _numbers(_normalize(value)) <= self.numbers

    def year_supported(self, date: str | int | None) -> bool:
        if date is None:
            return True
        return str(date)[:4] in self.numbers

    def text_supported(self, value: str) -> bool:
        """Numbers must all appear; most content words must appear."""
        if not self.numbers_supported(value):
            return False
        words = [w for w in _CONTENT_WORD.findall(_normalize(value)) if w not in _GLUE_WORDS]
        if len(words) < 3:
            return True
        found = sum(1 for word in words if word in self.words or word.rstrip("s") in self.words)
        return found / len(words) >= _MIN_BULLET_OVERLAP


class _Tracker:
    def __init__(self) -> None:
        self.removed: Counter[str] = Counter()

    def drop(self, category: str, count: int = 1) -> None:
        if count:
            self.removed[category] += count

    _MESSAGES: dict[str, tuple[str, str]] = {
        "full_name": ("The name suggested by the AI was not found in the resume and was removed.",) * 2,
        "location": ("A location not found in the resume was removed.",) * 2,
        "headline": ("A headline not supported by the resume text was removed.",) * 2,
        "summary": ("A summary not supported by the resume text was removed.",) * 2,
        "skills": ("1 skill not found in the resume text was removed.",
                   "{n} skills not found in the resume text were removed."),
        "experience_entries": ("1 work experience entry not found in the resume was removed.",
                               "{n} work experience entries not found in the resume were removed."),
        "experience_fields": ("1 work experience detail not found in the resume was removed.",
                              "{n} work experience details not found in the resume were removed."),
        "education_entries": ("1 education entry not found in the resume was removed.",
                              "{n} education entries not found in the resume were removed."),
        "education_fields": ("1 education detail not found in the resume was removed.",
                             "{n} education details not found in the resume were removed."),
        "project_entries": ("1 project not found in the resume was removed.",
                            "{n} projects not found in the resume were removed."),
        "project_fields": ("1 project detail not found in the resume was removed.",
                           "{n} project details not found in the resume were removed."),
        "certifications": ("1 certification not found in the resume was removed.",
                           "{n} certifications not found in the resume were removed."),
        "certification_fields": ("1 certification detail not found in the resume was removed.",
                                 "{n} certification details not found in the resume were removed."),
        "bullets": ("1 statement with details or metrics not found in the resume was removed.",
                    "{n} statements with details or metrics not found in the resume were removed."),
    }

    def warnings(self) -> list[str]:
        result: list[str] = []
        for key, count in self.removed.items():
            if count:
                singular, plural = self._MESSAGES[key]
                result.append((singular if count == 1 else plural).format(n=count))
        return result

    @property
    def total(self) -> int:
        return sum(self.removed.values())


def _keep_short(value: str | None, source: SourceText, tracker: _Tracker, category: str) -> str | None:
    if value is None or source.contains(value):
        return value
    tracker.drop(category)
    return None


def _keep_list(values: list[str], source: SourceText, tracker: _Tracker, category: str) -> list[str]:
    kept = [value for value in values if source.contains(value)]
    tracker.drop(category, len(values) - len(kept))
    return kept


def _keep_bullets(values: list[str], source: SourceText, tracker: _Tracker) -> list[str]:
    kept = [value for value in values if source.text_supported(value)]
    tracker.drop("bullets", len(values) - len(kept))
    return kept


def _keep_year(value: str | int | None, source: SourceText, tracker: _Tracker, category: str) -> object:
    if source.year_supported(value):
        return value
    tracker.drop(category)
    return None


def _ground_skills(skills: SkillSet, source: SourceText, tracker: _Tracker) -> SkillSet:
    seen: set[str] = set()
    grounded: dict[str, list[str]] = {}
    for category in SKILL_CATEGORIES:
        kept: list[str] = []
        for skill in _keep_list(getattr(skills, category), source, tracker, "skills"):
            key = skill.casefold()
            if key not in seen:  # a skill belongs to one category only
                seen.add(key)
                kept.append(skill)
        grounded[category] = kept
    return SkillSet(**grounded)


def _ground_work(item: WorkExperience, source: SourceText, tracker: _Tracker) -> WorkExperience | None:
    company = _keep_short(item.company, source, tracker, "experience_fields")
    title = _keep_short(item.job_title, source, tracker, "experience_fields")
    if company is None and title is None:
        tracker.drop("experience_entries")
        return None
    return WorkExperience(
        company=company,
        job_title=title,
        employment_type=_keep_short(item.employment_type, source, tracker, "experience_fields"),
        location=_keep_short(item.location, source, tracker, "experience_fields"),
        start_date=_keep_year(item.start_date, source, tracker, "experience_fields"),  # type: ignore[arg-type]
        end_date=_keep_year(item.end_date, source, tracker, "experience_fields"),  # type: ignore[arg-type]
        is_current=item.is_current,
        responsibilities=_keep_bullets(item.responsibilities, source, tracker),
        achievements=_keep_bullets(item.achievements, source, tracker),
        technologies=_keep_list(item.technologies, source, tracker, "skills"),
    )


def _ground_education(item: Education, source: SourceText, tracker: _Tracker) -> Education | None:
    institution = _keep_short(item.institution, source, tracker, "education_fields")
    degree = _keep_short(item.degree, source, tracker, "education_fields")
    if institution is None and degree is None:
        tracker.drop("education_entries")
        return None
    return Education(
        institution=institution,
        degree=degree,
        specialization=_keep_short(item.specialization, source, tracker, "education_fields"),
        start_year=_keep_year(item.start_year, source, tracker, "education_fields"),  # type: ignore[arg-type]
        graduation_year=_keep_year(item.graduation_year, source, tracker, "education_fields"),  # type: ignore[arg-type]
        grade=_keep_short(item.grade, source, tracker, "education_fields"),
    )


def _ground_project(item: Project, source: SourceText, tracker: _Tracker) -> Project | None:
    name = _keep_short(item.name, source, tracker, "project_fields")
    description = item.description
    if description is not None and not source.text_supported(description):
        tracker.drop("project_fields")
        description = None
    if name is None and description is None:
        tracker.drop("project_entries")
        return None
    return Project(
        name=name,
        description=description,
        technologies=_keep_list(item.technologies, source, tracker, "skills"),
        contributions=_keep_bullets(item.contributions, source, tracker),
        results=_keep_bullets(item.results, source, tracker),
    )


def _ground_certification(item: Certification, source: SourceText, tracker: _Tracker) -> Certification | None:
    if item.name is None or not source.contains(item.name):
        tracker.drop("certifications")
        return None
    return Certification(
        name=item.name,
        issuer=_keep_short(item.issuer, source, tracker, "certification_fields"),
        date=_keep_year(item.date, source, tracker, "certification_fields"),  # type: ignore[arg-type]
    )


def ground_extraction(extraction: LLMResumeExtraction, resume_text: str) -> GroundingResult:
    """Return a copy of ``extraction`` containing only values the resume supports."""
    source = SourceText(resume_text)
    tracker = _Tracker()

    full_name = extraction.full_name
    if full_name is not None:
        tokens = [t for t in re.split(r"[\s.,]+", full_name) if t]
        if not tokens or not all(source.contains(token) for token in tokens):
            tracker.drop("full_name")
            full_name = None

    headline = extraction.headline
    if headline is not None and not source.text_supported(headline):
        tracker.drop("headline")
        headline = None
    summary = extraction.summary
    if summary is not None and not source.text_supported(summary):
        tracker.drop("summary")
        summary = None

    grounded = LLMResumeExtraction(
        full_name=full_name,
        location=_keep_short(extraction.location, source, tracker, "location"),
        headline=headline,
        summary=summary,
        skills=_ground_skills(extraction.skills, source, tracker),
        work_experience=[
            w for item in extraction.work_experience if (w := _ground_work(item, source, tracker))
        ],
        education=[
            e for item in extraction.education if (e := _ground_education(item, source, tracker))
        ],
        projects=[p for item in extraction.projects if (p := _ground_project(item, source, tracker))],
        certifications=[
            c for item in extraction.certifications if (c := _ground_certification(item, source, tracker))
        ],
        achievements=_keep_bullets(extraction.achievements, source, tracker),
    )
    return GroundingResult(extraction=grounded, warnings=tracker.warnings(), removed_count=tracker.total)
