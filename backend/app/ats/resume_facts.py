"""What the ATS analyzer reads from one resume.

Two sources, both produced by the Phase 3 pipeline:

* the cleaned text extracted from the uploaded file (always present for an
  eligible resume), split into sections by recognising common headings; and
* the AI extraction for that resume (structured work entries, projects, dates),
  when the resume was processed with an LLM. Without it the analysis still runs
  on the text alone, and components that need structured data are reported as
  not assessable.

The analysis looks at this resume version as uploaded. Corrections made in the
career profile are not applied, because they are not part of the document an
employer's system would receive.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.ats.text import fingerprint, normalize_space
from app.job_discovery.skills import find_skills
from app.matching.skills import canonical_skills
from app.schemas.resume_extraction import SKILL_CATEGORIES, CandidateProfileData

HEADER = "header"  # lines before the first recognised heading (name, contact details, ...)
OTHER = "other"
DEMONSTRATED_SECTIONS = frozenset({"experience", "projects", "certifications"})

_SECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rf"^(?:{pattern})$", re.I))
    for name, pattern in (
        ("summary", r"(professional |career |executive |personal )?(summary|profile|objective|overview|statement)"
                    r"|about( me)?|summary of qualifications"),
        ("skills", r"((technical|core|key|relevant|professional|it|software) )?(skills|competencies|expertise|"
                   r"proficiencies|skill set|skillset)( (and|&) (tools|technologies|expertise|abilities))?"
                   r"|technologies|tech(nical)? stack|tools( (and|&) technologies)?|programming languages"
                   r"( (and|&) (frameworks|tools))?"),
        ("experience", r"((professional|work|relevant|employment|career|industry) )?(experience|history)"
                       r"|employment( history)?|work history|career history|internships?|positions held"),
        ("education", r"education( (and|&) (training|qualifications|certifications))?"
                      r"|academic (background|qualifications|history)|qualifications"),
        ("projects", r"((personal|academic|key|selected|side|notable|technical) )?projects?"),
        ("certifications", r"certifications?( (and|&) (licen[cs]es|training|courses))?|licen[cs]es( (and|&) "
                           r"certifications)?|certificates|courses|training"),
        ("achievements", r"(awards|achievements|honors|honours|accomplishments)( (and|&) (awards|achievements|"
                         r"honors|honours|recognition))?"),
        ("publications", r"publications|research|patents"),
        ("languages", r"(spoken )?languages"),
        ("volunteering", r"volunteer(ing| experience| work)?|community involvement"),
        ("interests", r"interests|hobbies( (and|&) interests)?"),
    )
)
_HEADING_TRIM = re.compile(r"^[\W_]+|[\W_]+$")
_NUMBER = re.compile(r"\d")


@dataclass(frozen=True)
class ResumeSection:
    name: str
    heading: str | None
    lines: tuple[str, ...]

    @property
    def word_count(self) -> int:
        return sum(len(line.split()) for line in self.lines)


@dataclass(frozen=True)
class EvidenceUnit:
    """A bullet or description that can show work done: from a role or a project."""

    kind: str  # "experience" | "projects"
    text: str


def heading_name(line: str) -> str | None:
    """The section a heading line introduces, or None when the line is not a heading."""
    text = _HEADING_TRIM.sub("", normalize_space(line)).replace("’", "'")
    if not text or len(text.split()) > 6 or len(text) > 60:
        return None
    for name, pattern in _SECTION_PATTERNS:
        if pattern.match(text):
            return name
    return None


def split_resume_sections(text: str) -> list[ResumeSection]:
    sections: list[ResumeSection] = []
    name, heading, lines = HEADER, None, []
    for raw in text.splitlines():
        line = normalize_space(raw)
        if not line:
            continue
        found = heading_name(line)
        if found is not None:
            if lines or heading is not None:
                sections.append(ResumeSection(name, heading, tuple(lines)))
            name, heading, lines = found, line, []
        else:
            lines.append(line)
    if lines or heading is not None:
        sections.append(ResumeSection(name, heading, tuple(lines)))
    return sections


@dataclass
class ResumeFacts:
    text: str
    sections: list[ResumeSection]
    data: CandidateProfileData | None = None
    extraction_needs_review: bool = False
    extraction_warning_count: int = 0
    file_type: str = "pdf"
    page_count: int | None = None
    _locations: dict[str, set[str]] | None = field(default=None, repr=False)

    @property
    def has_extraction(self) -> bool:
        return self.data is not None

    @property
    def headed_sections(self) -> set[str]:
        return {section.name for section in self.sections if section.heading is not None}

    def section_lines(self, *names: str) -> list[str]:
        return [line for section in self.sections if section.name in names for line in section.lines]

    def has_section(self, name: str) -> bool:
        """A section counts when it has a heading with content, or the extraction found entries for it."""
        if any(section.name == name and section.lines for section in self.sections):
            return True
        data = self.data
        if data is None:
            return False
        return {
            "summary": bool(data.summary.summary or data.summary.headline),
            "skills": not data.skills.is_empty(),
            "experience": bool(data.work_experience),
            "education": bool(data.education),
            "projects": bool(data.projects),
            "certifications": bool(data.certifications),
            "achievements": bool(data.achievements),
        }.get(name, False)

    # ------------------------------------------------------------------ skills
    def skill_locations(self) -> dict[str, set[str]]:
        """Canonical skill -> resume sections where it appears (e.g. {"Python": {"skills", "experience"}})."""
        if self._locations is not None:
            return self._locations
        locations: dict[str, set[str]] = {}

        def add(skills: Iterable[str], where: str) -> None:
            for skill in skills:
                locations.setdefault(skill, set()).add(where)

        for section in self.sections:
            where = OTHER if section.name == HEADER else section.name
            for line in section.lines:
                add(find_skills(line), where)
        data = self.data
        if data is not None:
            for category in SKILL_CATEGORIES:
                for item in getattr(data.skills, category):
                    add(canonical_skills(item), "skills")
            for entry in data.work_experience:
                for item in entry.technologies:
                    add(canonical_skills(item), "experience")
                for line in [entry.job_title or "", *entry.responsibilities, *entry.achievements]:
                    add(find_skills(line), "experience")
            for project in data.projects:
                for item in project.technologies:
                    add(canonical_skills(item), "projects")
                for line in [project.name or "", project.description or "", *project.contributions, *project.results]:
                    add(find_skills(line), "projects")
            for certification in data.certifications:
                add(find_skills(certification.name or ""), "certifications")
            for line in [data.summary.headline or "", data.summary.summary or ""]:
                add(find_skills(line), "summary")
        self._locations = locations
        return locations

    # ------------------------------------------------------------------ work evidence
    def evidence_units(self) -> list[EvidenceUnit]:
        """Bullets and descriptions from roles and projects (structured data first, else section text)."""
        units: list[EvidenceUnit] = []
        data = self.data
        if data is not None and (data.work_experience or data.projects):
            for entry in data.work_experience:
                for line in [*entry.responsibilities, *entry.achievements]:
                    units.append(EvidenceUnit("experience", line))
            for project in data.projects:
                for line in [project.description or "", *project.contributions, *project.results]:
                    if line:
                        units.append(EvidenceUnit("projects", line))
            if units:
                return units
        for name in ("experience", "projects"):
            units.extend(EvidenceUnit(name, line) for line in self.section_lines(name))
        return units

    def experience_bullets(self) -> list[str]:
        data = self.data
        if data is not None and data.work_experience:
            return [line for entry in data.work_experience for line in [*entry.responsibilities, *entry.achievements]]
        return [line for line in self.section_lines("experience") if len(line.split()) >= 5]

    @staticmethod
    def has_number(text: str) -> bool:
        return bool(_NUMBER.search(text))


def build_resume_facts(
    text: str,
    data: CandidateProfileData | None,
    *,
    needs_review: bool = False,
    warning_count: int = 0,
    file_type: str = "pdf",
    page_count: int | None = None,
) -> ResumeFacts:
    return ResumeFacts(
        text=text,
        sections=split_resume_sections(text),
        data=data,
        extraction_needs_review=needs_review,
        extraction_warning_count=warning_count,
        file_type=file_type,
        page_count=page_count,
    )


def resume_fingerprint(
    resume_sha256: str, text: str, data: dict[str, Any] | None, schema_version: str | None
) -> str:
    """Changes when the file, its extracted text, or its AI extraction changes."""
    payload = json.dumps(data, sort_keys=True, default=str) if data is not None else None
    return fingerprint("resume", resume_sha256, text, payload, schema_version)
