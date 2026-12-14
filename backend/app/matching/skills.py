"""Skill normalisation and evidence for matching.

Jobs store canonical skill names from the curated vocabulary in
``app.job_discovery.skills`` (Phase 4). Candidate skills are free text from the
resume or the user's edits, so each one is mapped to the same vocabulary:

1. An exact, case-insensitive match against a canonical name or alias
   ("reactjs" -> React, "Postgres" -> PostgreSQL, "golang" -> Go).
2. Otherwise the vocabulary's phrase matcher runs on the item, so
   "AWS (EC2, S3)" counts as AWS.

Anything else stays unrecognised: it is shown to the user but never compared,
because guessing equivalences ("Java" ~ "JavaScript") would be wrong. Related but
different skills (React vs React Native) are distinct vocabulary entries.

Evidence records where each skill appears in the profile. A skill that only
appears in the headline or summary is "weakly evidenced" and earns half credit.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from app.job_discovery.skills import VOCABULARY, find_skills
from app.schemas.profile import ProfileRead
from app.schemas.resume_extraction import SKILL_CATEGORIES

EVIDENCE_SKILLS = "skills"
EVIDENCE_EXPERIENCE = "experience"
EVIDENCE_PROJECTS = "projects"
EVIDENCE_CERTIFICATIONS = "certifications"
EVIDENCE_SUMMARY = "summary"
STRONG_EVIDENCE = frozenset({EVIDENCE_SKILLS, EVIDENCE_EXPERIENCE, EVIDENCE_PROJECTS, EVIDENCE_CERTIFICATIONS})
WEAK_CREDIT = 0.5

_VERSION_SUFFIX = re.compile(r"\s+v?\d+(\.\d+)*\+?$")


def _key(text: str) -> str:
    text = " ".join(text.casefold().replace("-", " ").replace("_", " ").split())
    return _VERSION_SUFFIX.sub("", text).strip()


@lru_cache(maxsize=1)
def _alias_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for term in VOCABULARY:
        for alias in (term.name, *term.aliases):
            index.setdefault(_key(alias), term.name)
    return index


def canonical_skills(item: str) -> list[str]:
    """Canonical vocabulary names for one skill entry ([] when it is not recognised)."""
    text = " ".join(item.split())
    if not text:
        return []
    exact = _alias_index().get(_key(text))
    if exact:
        return [exact]
    return find_skills(text)


@dataclass
class CandidateSkills:
    """Recognised skills with the profile sections that show them."""

    evidence: dict[str, set[str]] = field(default_factory=dict)
    # Entries from the skills section that are not in the vocabulary.
    unrecognised: list[str] = field(default_factory=list)

    def add(self, skills: Iterable[str], source: str) -> None:
        for skill in skills:
            self.evidence.setdefault(skill, set()).add(source)

    def credit(self, skill: str) -> float:
        sources = self.evidence.get(skill)
        if not sources:
            return 0.0
        return 1.0 if sources & STRONG_EVIDENCE else WEAK_CREDIT

    def sources(self, skill: str) -> list[str]:
        return sorted(self.evidence.get(skill, set()))

    @property
    def names(self) -> list[str]:
        return sorted(self.evidence)


def _text_skills(texts: Iterable[str | None]) -> list[str]:
    found: list[str] = []
    for text in texts:
        if text:
            found.extend(find_skills(text))
    return found


def candidate_skills(profile: ProfileRead) -> CandidateSkills:
    result = CandidateSkills()
    seen_unrecognised: set[str] = set()
    for category in SKILL_CATEGORIES:
        for item in getattr(profile.skills, category).value or []:
            names = canonical_skills(item)
            if names:
                result.add(names, EVIDENCE_SKILLS)
            elif item.casefold() not in seen_unrecognised:
                seen_unrecognised.add(item.casefold())
                result.unrecognised.append(item)

    for entry in profile.work_experience.value:
        for item in entry.technologies:
            result.add(canonical_skills(item), EVIDENCE_EXPERIENCE)
        result.add(_text_skills([entry.job_title, *entry.responsibilities, *entry.achievements]), EVIDENCE_EXPERIENCE)

    for project in profile.projects.value:
        for item in project.technologies:
            result.add(canonical_skills(item), EVIDENCE_PROJECTS)
        result.add(_text_skills([project.name, project.description, *project.contributions]), EVIDENCE_PROJECTS)

    result.add(_text_skills([item.name for item in profile.certifications.value]), EVIDENCE_CERTIFICATIONS)
    result.add(_text_skills([profile.summary.headline.value, profile.summary.summary.value]), EVIDENCE_SUMMARY)
    return result


def role_skills(technologies: Iterable[str], texts: Iterable[str | None]) -> set[str]:
    """Canonical skills shown by one work entry (used to find relevant roles)."""
    found: set[str] = set()
    for item in technologies:
        found.update(canonical_skills(item))
    found.update(_text_skills(texts))
    return found
