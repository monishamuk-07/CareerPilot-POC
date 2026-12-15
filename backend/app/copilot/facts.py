"""Verified candidate facts: the only information about the candidate a generated draft may rely on.

Facts come from the career profile: values the AI extracted from the resume (each
one already checked against the resume text when it was extracted) and the
user's own corrections, which take precedence. Every fact has a stable id that
the model must cite, and that the validator checks.

What is deliberately left out, so it never reaches a language model:
the name, email, phone, location and profile links. Free text is also passed
through contact-detail and identity redaction, in case a bullet repeats them.
The candidate's name is kept on this object only to fill the signature after
validation, on the server.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.ats.redaction import redact_identity
from app.ats.text import fingerprint
from app.job_discovery.skills import find_skills
from app.matching.skills import canonical_skills
from app.parsers.contact_details import redact_contact_details
from app.schemas.profile import ProfileRead
from app.schemas.resume_extraction import (
    SKILL_CATEGORIES,
    CandidateProfileData,
    Certification,
    Education,
    PersonalInfo,
    ProfessionalSummary,
    Project,
    SkillSet,
    WorkExperience,
)

SKILL_LABELS = {
    "programming_languages": "Programming languages",
    "frameworks": "Frameworks",
    "ai_ml": "AI and machine learning",
    "databases": "Databases",
    "cloud_devops": "Cloud and DevOps",
    "tools_platforms": "Tools and platforms",
    "other": "Other skills",
}


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str  # headline | summary | experience_total | skills | role | role_bullet | project | project_bullet
    #            | education | certification | achievement
    text: str


@dataclass
class CandidateFacts:
    facts: list[Fact]
    full_name: str | None = None  # server side only: never part of a prompt
    total_years: float | None = None
    review_required: bool = False
    source_resume: str | None = None
    _by_id: dict[str, Fact] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._by_id = {fact.id: fact for fact in self.facts}

    @property
    def ids(self) -> set[str]:
        return set(self._by_id)

    def get(self, fact_id: str) -> Fact | None:
        return self._by_id.get(fact_id)

    def texts(self, ids: Iterable[str]) -> str:
        return "\n".join(self._by_id[i].text for i in ids if i in self._by_id)

    @property
    def all_text(self) -> str:
        return "\n".join(fact.text for fact in self.facts)

    @property
    def skills(self) -> set[str]:
        """Canonical names of every skill the facts show."""
        names: set[str] = set()
        for fact in self.facts:
            if fact.kind == "skills":
                for item in fact.text.split(":", 1)[-1].split(","):
                    names.update(canonical_skills(item))
            names.update(find_skills(fact.text))
        return names

    @property
    def is_empty(self) -> bool:
        return not any(fact.kind not in ("headline", "summary") for fact in self.facts)

    @property
    def fingerprint(self) -> str:
        """Changes when any fact that could be sent changes (not the name: it is only filled in when shown)."""
        return fingerprint("facts", [(fact.id, fact.text) for fact in self.facts])

    def limited(self, max_chars: int) -> "CandidateFacts":
        """The facts that fit in ``max_chars`` (in priority order: the most useful first)."""
        kept: list[Fact] = []
        used = 0
        for fact in self.facts:
            size = len(fact.id) + len(fact.text) + 4
            if used + size > max_chars:
                continue  # a shorter fact further down may still fit
            kept.append(fact)
            used += size
        return CandidateFacts(kept, full_name=self.full_name, total_years=self.total_years,
                              review_required=self.review_required, source_resume=self.source_resume)

    def prompt_block(self) -> str:
        return "\n".join(f"[{fact.id}] {fact.text}" for fact in self.facts)


def _dates(start: str | int | None, end: str | int | None, current: bool) -> str:
    if not start and not end and not current:
        return ""
    end_text = "present" if current else (str(end) if end else "?")
    return f" ({start or '?'} to {end_text})"


def _join(*parts: str | None, sep: str = ", ") -> str:
    return sep.join(part for part in parts if part)


def build_facts(profile: ProfileRead) -> CandidateFacts:
    """Facts from the user's career profile (AI values grounded in the resume, plus the user's corrections)."""
    data = CandidateProfileData(
        personal=PersonalInfo(full_name=profile.personal.full_name.value),
        summary=ProfessionalSummary(headline=profile.summary.headline.value, summary=profile.summary.summary.value),
        skills=SkillSet(**{category: getattr(profile.skills, category).value or [] for category in SKILL_CATEGORIES}),
        work_experience=profile.work_experience.value or [],
        education=profile.education.value or [],
        projects=profile.projects.value or [],
        certifications=profile.certifications.value or [],
        achievements=profile.achievements.value or [],
    )
    experience = profile.total_experience
    return facts_from_data(
        data,
        total_years=experience.years if experience is not None else None,
        review_required=profile.review_required,
        source_resume=profile.source_resume.original_filename if profile.source_resume is not None else None,
    )


def facts_from_data(
    data: CandidateProfileData,
    *,
    total_years: float | None = None,
    review_required: bool = False,
    source_resume: str | None = None,
) -> CandidateFacts:
    name = data.personal.full_name

    def clean(text: str | None) -> str:
        if not text:
            return ""
        return " ".join(redact_identity(redact_contact_details(text), name).split())

    facts: list[Fact] = []

    def add(fact_id: str, kind: str, text: str | None, *, cleaned: bool = False) -> None:
        """Add a fact. ``cleaned``: the text was assembled from parts that were each redacted already."""
        value = " ".join(text.split()) if cleaned and text else clean(text)
        if value:
            facts.append(Fact(fact_id, kind, value))

    def tech(items: list[str]) -> str:
        return f". Technologies: {clean(', '.join(items))}" if items else ""

    if total_years is not None and total_years >= 1:
        add("exp-total", "experience_total", f"Total dated work experience: {math.floor(total_years)} years")
    add("headline", "headline", data.summary.headline)
    add("summary", "summary", data.summary.summary)
    for category in SKILL_CATEGORIES:
        values: list[str] = getattr(data.skills, category)
        if values:
            add(f"skills-{category.replace('_', '-')}", "skills", f"{SKILL_LABELS[category]}: {clean(', '.join(values))}",
                cleaned=True)

    roles: list[WorkExperience] = data.work_experience
    for index, role in enumerate(roles, start=1):
        title = _join(clean(role.job_title), clean(role.company), sep=" at ") or "Role"
        kind_of = f", {clean(role.employment_type)}" if role.employment_type else ""
        add(f"role-{index}", "role",
            f"{title}{_dates(role.start_date, role.end_date, role.is_current)}{kind_of}{tech(role.technologies)}",
            cleaned=True)
        for bullet_index, bullet in enumerate([*role.responsibilities, *role.achievements], start=1):
            add(f"role-{index}-b{bullet_index}", "role_bullet", bullet)

    projects: list[Project] = data.projects
    for index, project in enumerate(projects, start=1):
        description = clean(project.description).rstrip(". ")
        add(f"proj-{index}", "project",
            f"Project {clean(project.name) or index}{': ' + description if description else ''}"
            f"{tech(project.technologies)}", cleaned=True)
        for bullet_index, bullet in enumerate([*project.contributions, *project.results], start=1):
            add(f"proj-{index}-b{bullet_index}", "project_bullet", bullet)

    schools: list[Education] = data.education
    for index, school in enumerate(schools, start=1):
        specialization = school.specialization
        if specialization and school.degree and specialization.casefold() in school.degree.casefold():
            specialization = None
        degree = _join(clean(school.degree), clean(specialization), sep=" in ")
        add(f"edu-{index}", "education",
            _join(degree, clean(school.institution), str(school.graduation_year) if school.graduation_year else None,
                  f"grade {clean(school.grade)}" if school.grade else None), cleaned=True)

    certifications: list[Certification] = data.certifications
    for index, certification in enumerate(certifications, start=1):
        add(f"cert-{index}", "certification",
            _join(clean(certification.name), clean(certification.issuer),
                  str(certification.date) if certification.date else None), cleaned=True)

    for index, achievement in enumerate(data.achievements, start=1):
        add(f"ach-{index}", "achievement", achievement)

    return CandidateFacts(
        facts,
        full_name=name,
        total_years=total_years,
        review_required=review_required,
        source_resume=source_resume,
    )
