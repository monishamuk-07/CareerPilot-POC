"""Deterministic, explainable job relevance scores.

    overall = w_semantic * semantic + w_skills * skills + w_experience * experience

Every component is on a 0-100 scale. A component that cannot be assessed
(the job states no skills or experience, or the dates are ambiguous) is
recorded as unknown and counts as ``unknown_score`` (neutral, 50 by default) or
the semantic score, whichever is lower. So missing information is never a
perfect match, and it cannot make an unrelated job look more relevant than its
text does. The result is a relevance estimate for ranking jobs, not a
probability of being hired.

The same inputs always give the same output: no randomness, no clock reads
(``today`` is passed in), and scores are rounded to one decimal.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings
from app.job_discovery.normalization import normalize_title_key
from app.matching.experience import CandidateExperience, experience_fit
from app.matching.skills import CandidateSkills, role_skills
from app.schemas.resume_extraction import WorkExperience

SCORING_VERSION = "1"
REQUIRED_SHARE = 0.8  # when a job lists both required and preferred skills
MAX_RELEVANT_ROLES = 5
_GENERIC_TITLE_WORDS = frozenset(
    {
        "senior", "sr", "junior", "jr", "lead", "principal", "staff", "head", "chief", "associate",
        "intern", "trainee", "graduate", "engineer", "developer", "manager", "specialist", "consultant",
        "analyst", "officer", "assistant", "executive", "of", "and", "the", "for", "a", "an", "in", "i", "ii",
        "iii", "iv", "1", "2", "3", "4",
    }
)


@dataclass(frozen=True)
class MatchingConfig:
    weight_semantic: float = 0.6
    weight_skills: float = 0.3
    weight_experience: float = 0.1
    unknown_score: float = 50.0
    semantic_floor: float = 0.25
    semantic_ceiling: float = 0.90

    @classmethod
    def from_settings(cls, settings: Settings) -> "MatchingConfig":
        return cls(
            weight_semantic=settings.match_weight_semantic,
            weight_skills=settings.match_weight_skills,
            weight_experience=settings.match_weight_experience,
            unknown_score=settings.match_unknown_component_score,
            semantic_floor=settings.match_semantic_floor,
            semantic_ceiling=settings.match_semantic_ceiling,
        )

    @property
    def version(self) -> str:
        """Changes whenever the formula or its parameters change, which makes old matches stale."""
        raw = (
            f"{SCORING_VERSION}|{self.weight_semantic}|{self.weight_skills}|{self.weight_experience}|"
            f"{self.unknown_score}|{self.semantic_floor}|{self.semantic_ceiling}"
        )
        return f"{SCORING_VERSION}-{hashlib.sha256(raw.encode()).hexdigest()[:12]}"

    def weights(self) -> dict[str, float]:
        return {"semantic": self.weight_semantic, "skills": self.weight_skills, "experience": self.weight_experience}


@dataclass(frozen=True)
class JobRequirements:
    title: str
    required_skills: list[str]
    preferred_skills: list[str]
    mentioned_skills: list[str]
    experience_min: int | None
    experience_max: int | None


@dataclass
class MatchResult:
    overall: float
    semantic: float
    skills: float | None
    experience: float | None
    matched_skills: list[str]
    missing_skills: list[str]
    details: dict[str, Any] = field(default_factory=dict)


def _round(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 1)


def semantic_score(similarity: float, config: MatchingConfig) -> float:
    """Map cosine similarity linearly onto 0-100 between the configured floor and ceiling."""
    span = config.semantic_ceiling - config.semantic_floor
    return _round(100.0 * (similarity - config.semantic_floor) / span)


def label_for(score: float) -> str:
    if score >= 75:
        return "strong"
    if score >= 60:
        return "good"
    if score >= 40:
        return "fair"
    return "low"


# --------------------------------------------------------------------------- skills
def skill_component(candidate: CandidateSkills, job: JobRequirements) -> dict[str, Any]:
    required = list(dict.fromkeys(job.required_skills))
    preferred = [skill for skill in dict.fromkeys(job.preferred_skills) if skill not in required]
    if required:
        basis = "required_and_preferred" if preferred else "required"
    elif preferred:
        basis = "preferred"
    elif job.mentioned_skills:
        basis = "mentioned"
        required = list(dict.fromkeys(job.mentioned_skills))
    else:
        return {
            "score": None, "status": "unknown", "basis": "none", "required": [], "preferred": [],
            "matched": [], "weak": [], "missing": [],
            "note": "The job description does not name any skills we can compare.",
        }

    def assess(skills: list[str]) -> list[dict[str, Any]]:
        rows = []
        for skill in skills:
            credit = candidate.credit(skill)
            status = "matched" if credit == 1.0 else ("weak" if credit > 0 else "missing")
            rows.append({"skill": skill, "status": status, "evidence": candidate.sources(skill)})
        return rows

    required_rows = assess(required)
    preferred_rows = assess(preferred)

    def coverage(skills: list[str]) -> float:
        return sum(candidate.credit(skill) for skill in skills) / len(skills)

    if basis == "required_and_preferred":
        value = 100.0 * (REQUIRED_SHARE * coverage(required) + (1 - REQUIRED_SHARE) * coverage(preferred))
    elif basis == "preferred":
        value = 100.0 * coverage(preferred)
    else:
        value = 100.0 * coverage(required)

    rows = required_rows + preferred_rows
    note = None
    if not candidate.evidence:
        note = "No recognised skills were found in your profile."
    return {
        "score": _round(value),
        "status": "known",
        "basis": basis,
        "required": required_rows,
        "preferred": preferred_rows,
        "matched": [row["skill"] for row in rows if row["status"] == "matched"],
        "weak": [row["skill"] for row in rows if row["status"] == "weak"],
        "missing": [row["skill"] for row in rows if row["status"] == "missing"],
        "note": note,
    }


# --------------------------------------------------------------------------- experience
def _title_words(title: str | None) -> set[str]:
    if not title:
        return set()
    return {word for word in normalize_title_key(title).split() if word not in _GENERIC_TITLE_WORDS}


def relevant_roles(entries: list[WorkExperience], job: JobRequirements) -> list[dict[str, Any]]:
    wanted = set(job.required_skills) | set(job.preferred_skills) | set(job.mentioned_skills)
    job_words = _title_words(job.title)
    roles: list[dict[str, Any]] = []
    for entry in entries:
        shared_skills = sorted(
            role_skills(entry.technologies, [entry.job_title, *entry.responsibilities, *entry.achievements]) & wanted
        )
        shared_words = sorted(_title_words(entry.job_title) & job_words)
        if not shared_skills and not shared_words:
            continue
        roles.append(
            {
                "job_title": entry.job_title,
                "company": entry.company,
                "start_date": entry.start_date,
                "end_date": entry.end_date,
                "is_current": entry.is_current,
                "shared_skills": shared_skills,
                "shared_title_terms": shared_words,
            }
        )
    roles.sort(key=lambda role: (-len(role["shared_skills"]) - len(role["shared_title_terms"])))
    return roles[:MAX_RELEVANT_ROLES]


def experience_component(
    candidate: CandidateExperience, entries: list[WorkExperience], job: JobRequirements
) -> dict[str, Any]:
    fit = experience_fit(candidate, job.experience_min, job.experience_max)
    notes = {
        "job_unspecified": "The job does not state how much experience it needs.",
        "candidate_unknown": "Your profile has no work experience entries to compare.",
        "ambiguous": "Your work dates are not precise enough to tell whether you meet the requirement.",
    }
    return {
        "score": fit.score,
        "status": "known" if fit.score is not None else "unknown",
        "fit": fit.status,
        "required_min_years": fit.required_min,
        "required_max_years": fit.required_max,
        "candidate_min_years": candidate.min_years,
        "candidate_max_years": candidate.max_years,
        "candidate_exact": candidate.exact,
        "undated_entries": candidate.undated_entries,
        "relevant_roles": relevant_roles(entries, job),
        "note": notes.get(fit.status),
    }


# --------------------------------------------------------------------------- combine
def _years(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{value:g} year" + ("" if value == 1 else "s")


def _explanations(semantic: float, skills: dict[str, Any], experience: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    if semantic >= 70:
        lines.append(f"Your profile reads as closely related to this role (semantic similarity {semantic:g}/100).")
    elif semantic >= 40:
        lines.append(f"Your profile is partly related to this role (semantic similarity {semantic:g}/100).")
    else:
        lines.append(f"Your profile is not closely related to this role's description (semantic similarity {semantic:g}/100).")

    if skills["status"] == "unknown":
        lines.append(skills["note"])
    else:
        def shown(rows: list[dict[str, Any]]) -> int:
            return sum(1 for row in rows if row["status"] == "matched")

        required, preferred = skills["required"], skills["preferred"]
        basis = skills["basis"]
        if basis == "required_and_preferred":
            lines.append(
                f"You show {shown(required)} of {len(required)} required skills "
                f"and {shown(preferred)} of {len(preferred)} preferred skills."
            )
        elif basis == "preferred":
            lines.append(f"The job lists only preferred skills; you show {shown(preferred)} of {len(preferred)}.")
        else:
            noun = "required" if basis == "required" else "mentioned"
            lines.append(f"You show {shown(required)} of {len(required)} {noun} skills.")
        if skills["basis"] == "mentioned":
            lines.append("The job has no explicit requirements section, so skills mentioned anywhere in it were compared.")
        if skills["weak"]:
            lines.append("Only mentioned in your summary (add evidence from work or projects): " + ", ".join(skills["weak"]) + ".")
        if skills["missing"]:
            lines.append("Not found in your profile: " + ", ".join(skills["missing"]) + ".")
        if skills["note"]:
            lines.append(skills["note"])

    fit = experience["fit"]
    if fit in ("meets", "above_range", "below"):
        low, high = experience["required_min_years"], experience["required_max_years"]
        wanted = f"{low}+ years" if high is None else f"{low or 0}-{high} years"
        if experience["candidate_exact"]:
            have = _years(experience["candidate_min_years"])
        elif experience["candidate_max_years"] is None:
            have = f"at least {_years(experience['candidate_min_years'])}"
        else:
            have = f"{experience['candidate_min_years']:g}-{_years(experience['candidate_max_years'])}"
        verdict = {"meets": "which meets it", "above_range": "which is above the stated range",
                   "below": "which is below it"}[fit]
        lines.append(f"The job asks for {wanted}; your dated experience is {have}, {verdict}.")
    elif experience["note"]:
        lines.append(experience["note"])
    if experience["relevant_roles"]:
        titles = [role["job_title"] for role in experience["relevant_roles"] if role["job_title"]]
        if titles:
            lines.append("Relevant roles in your profile: " + ", ".join(titles) + ".")
    return lines


def score_match(
    *,
    similarity: float,
    candidate_skills: CandidateSkills,
    candidate_experience: CandidateExperience,
    work_entries: list[WorkExperience],
    job: JobRequirements,
    config: MatchingConfig,
) -> MatchResult:
    semantic = semantic_score(similarity, config)
    skills = skill_component(candidate_skills, job)
    experience = experience_component(candidate_experience, work_entries, job)

    components = {
        "semantic": {"score": semantic, "status": "known", "weight": config.weight_semantic},
        "skills": {"score": skills["score"], "status": skills["status"], "weight": config.weight_skills},
        "experience": {"score": experience["score"], "status": experience["status"], "weight": config.weight_experience},
    }
    unknown_value = min(config.unknown_score, semantic)
    overall = 0.0
    known_weight = 0.0
    for component in components.values():
        value = component["score"]
        if value is None:
            value = unknown_value
        else:
            known_weight += component["weight"]
        component["contribution"] = round(component["weight"] * value, 2)
        overall += component["weight"] * value
    overall = _round(overall)

    unknowns = [name for name, component in components.items() if component["status"] == "unknown"]
    details = {
        "scoring_version": config.version,
        "label": label_for(overall),
        "similarity": round(similarity, 4),
        "components": components,
        "unknown_components": unknowns,
        "unknown_component_score": config.unknown_score,
        "unknown_component_value": unknown_value,
        "data_completeness": round(known_weight, 2),
        "skills": skills,
        "experience": experience,
        "candidate_unrecognised_skills": candidate_skills.unrecognised[:20],
        "explanation": _explanations(semantic, skills, experience),
    }
    return MatchResult(
        overall=overall,
        semantic=semantic,
        skills=skills["score"],
        experience=experience["score"],
        matched_skills=skills["matched"],
        missing_skills=skills["missing"],
        details=details,
    )
