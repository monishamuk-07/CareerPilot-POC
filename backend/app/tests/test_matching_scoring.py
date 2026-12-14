"""Matching logic without a database: scores, skills, experience, determinism."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.matching.experience import CandidateExperience, candidate_experience, experience_fit
from app.matching.scoring import (
    JobRequirements,
    MatchingConfig,
    label_for,
    score_match,
    semantic_score,
    skill_component,
)
from app.matching.skills import CandidateSkills, canonical_skills, candidate_skills
from app.schemas.resume_extraction import WorkExperience
from app.tests.match_factories import profile_read

CONFIG = MatchingConfig()
TODAY = date(2026, 12, 14)


def requirements(**overrides: Any) -> JobRequirements:
    values: dict[str, Any] = {
        "title": "Backend Engineer",
        "required_skills": ["Python", "PostgreSQL"],
        "preferred_skills": [],
        "mentioned_skills": ["Python", "PostgreSQL"],
        "experience_min": None,
        "experience_max": None,
    }
    values.update(overrides)
    return JobRequirements(**values)


def skills_with(**evidence: list[str]) -> CandidateSkills:
    result = CandidateSkills()
    for source, names in evidence.items():
        result.add(names, source)
    return result


def role(start: str | None, end: str | None = None, current: bool = False, **extra: Any) -> WorkExperience:
    return WorkExperience(start_date=start, end_date=end, is_current=current, **extra)


def exp(min_months: int, max_months: int | None, entries: int = 1) -> CandidateExperience:
    return CandidateExperience(min_months=min_months, max_months=max_months, entries=entries, undated_entries=0)


# --------------------------------------------------------------------------- semantic normalisation
@pytest.mark.parametrize(
    ("similarity", "expected"),
    [(0.25, 0.0), (0.90, 100.0), (0.575, 50.0), (0.10, 0.0), (-0.5, 0.0), (0.99, 100.0), (0.38, 20.0)],
)
def test_semantic_similarity_maps_linearly_onto_0_100_and_clamps(similarity: float, expected: float) -> None:
    assert semantic_score(similarity, MatchingConfig(semantic_floor=0.25, semantic_ceiling=0.90)) == expected


def test_labels_follow_documented_bands() -> None:
    assert [label_for(score) for score in (100, 75, 74.9, 60, 59.9, 40, 39.9, 0)] == [
        "strong", "strong", "good", "good", "fair", "fair", "low", "low",
    ]


# --------------------------------------------------------------------------- skill normalisation
@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ("Python", ["Python"]),
        ("python 3", ["Python"]),
        ("reactjs", ["React"]),
        ("React.js", ["React"]),
        ("golang", ["Go"]),
        ("Go", ["Go"]),
        ("AWS (EC2, S3)", ["AWS"]),
        ("Underwater basket weaving", []),
    ],
)
def test_candidate_skill_entries_map_to_the_shared_vocabulary(item: str, expected: list[str]) -> None:
    assert canonical_skills(item) == expected


def test_related_but_different_skills_are_not_treated_as_equivalent() -> None:
    assert canonical_skills("Java") == ["Java"]
    assert canonical_skills("JavaScript") == ["JavaScript"]
    assert canonical_skills("React Native") == ["React Native"]
    candidate = skills_with(skills=["Java", "React Native"])
    result = skill_component(candidate, requirements(required_skills=["JavaScript", "React"]))
    assert result["matched"] == []
    assert result["missing"] == ["JavaScript", "React"]
    assert result["score"] == 0.0


def test_skill_evidence_comes_from_skills_work_projects_and_summary() -> None:
    profile = profile_read(
        skills={"programming_languages": ["python", "Cobol-ish scripting"]},
        work_experience=[{"job_title": "Engineer", "technologies": ["Docker"], "responsibilities": ["Ran Kubernetes clusters"]}],
        projects=[{"name": "Tracker", "technologies": ["TypeScript"]}],
        headline="Engineer who knows Terraform",
    )
    found = candidate_skills(profile)
    assert found.sources("Python") == ["skills"]
    assert found.sources("Docker") == ["experience"]
    assert found.sources("Kubernetes") == ["experience"]
    assert found.sources("TypeScript") == ["projects"]
    assert found.sources("Terraform") == ["summary"]
    assert found.unrecognised == ["Cobol-ish scripting"]
    assert found.credit("Python") == 1.0
    assert found.credit("Terraform") == 0.5  # mentioned only in the summary: weak evidence
    assert found.credit("Rust") == 0.0


# --------------------------------------------------------------------------- skill overlap
def test_required_skills_only() -> None:
    result = skill_component(skills_with(skills=["Python"]), requirements())
    assert result["basis"] == "required"
    assert result["score"] == 50.0
    assert result["matched"] == ["Python"] and result["missing"] == ["PostgreSQL"]


def test_required_and_preferred_skills_are_weighted_80_20() -> None:
    job = requirements(required_skills=["Python", "PostgreSQL"], preferred_skills=["Kubernetes", "Terraform"])
    result = skill_component(skills_with(skills=["Python", "PostgreSQL", "Kubernetes"]), job)
    assert result["basis"] == "required_and_preferred"
    assert result["score"] == 90.0  # 0.8 * 100 + 0.2 * 50
    assert result["missing"] == ["Terraform"]


def test_weakly_evidenced_skills_get_half_credit_and_are_reported() -> None:
    result = skill_component(skills_with(skills=["Python"], summary=["PostgreSQL"]), requirements())
    assert result["score"] == 75.0
    assert result["weak"] == ["PostgreSQL"]
    assert result["missing"] == []


def test_preferred_only_and_mentioned_only_jobs_are_compared_on_what_they_state() -> None:
    preferred = skill_component(
        skills_with(skills=["Python"]), requirements(required_skills=[], preferred_skills=["Python", "Go"])
    )
    assert (preferred["basis"], preferred["score"]) == ("preferred", 50.0)
    mentioned = skill_component(
        skills_with(skills=["Python"]), requirements(required_skills=[], mentioned_skills=["Python", "Go", "Rust", "C++"])
    )
    assert (mentioned["basis"], mentioned["score"]) == ("mentioned", 25.0)


def test_job_without_any_skills_is_unknown_not_a_perfect_match() -> None:
    result = skill_component(skills_with(skills=["Python"]), requirements(required_skills=[], mentioned_skills=[]))
    assert result["status"] == "unknown"
    assert result["score"] is None


def test_candidate_without_skills_scores_zero_with_a_note() -> None:
    result = skill_component(CandidateSkills(), requirements())
    assert result["score"] == 0.0
    assert result["note"] == "No recognised skills were found in your profile."


# --------------------------------------------------------------------------- experience bounds
def test_month_precise_dates_give_exact_experience_and_overlaps_count_once() -> None:
    entries = [role("2020-01", "2021-12"), role("2021-06", "2022-12")]
    result = candidate_experience(entries, TODAY)
    assert (result.min_months, result.max_months, result.exact) == (36, 36, True)


def test_year_only_dates_give_strict_bounds_instead_of_a_guess() -> None:
    result = candidate_experience([role("2019", "2021")], TODAY)
    # Dec 2019 - Jan 2021 at least (14 months), Jan 2019 - Dec 2021 at most (36 months).
    assert (result.min_months, result.max_months, result.exact) == (14, 36, False)


def test_current_role_runs_to_today_and_future_starts_are_ignored() -> None:
    result = candidate_experience([role("2025-01", current=True), role("2027-01", "2027-06")], TODAY)
    assert result.min_months == result.max_months == 24


def test_undated_entries_leave_the_upper_bound_unknown() -> None:
    result = candidate_experience([role("2020-01", "2021-12"), role(None)], TODAY)
    assert (result.min_months, result.max_months, result.undated_entries) == (24, None, 1)


@pytest.mark.parametrize(
    ("candidate", "minimum", "maximum", "status", "score"),
    [
        (exp(60, 60), 4, None, "meets", 100.0),
        (exp(120, 120), 2, 5, "above_range", 85.0),
        (exp(24, 24), 4, None, "below", 50.0),
        (exp(14, 36), 2, None, "ambiguous", None),  # 1.2 to 3 years against 2+: cannot tell
        (exp(14, 36), 1, None, "meets", 100.0),  # the lower bound already meets it
        (exp(14, 36), 4, None, "below", 75.0),  # even the upper bound is short
        (exp(60, 60), None, None, "job_unspecified", None),
        (exp(0, None, entries=0), 3, None, "candidate_unknown", None),
        (exp(0, None, entries=0), 0, 2, "meets", 100.0),  # entry-level roles need no experience
    ],
)
def test_experience_fit(
    candidate: CandidateExperience, minimum: int | None, maximum: int | None, status: str, score: float | None
) -> None:
    fit = experience_fit(candidate, minimum, maximum)
    assert (fit.status, fit.score) == (status, score)


# --------------------------------------------------------------------------- combined score
def _score(similarity: float = 0.705, job: JobRequirements | None = None, **kwargs: Any) -> Any:
    return score_match(
        similarity=similarity,
        candidate_skills=kwargs.get("skills", skills_with(skills=["Python", "PostgreSQL"])),
        candidate_experience=kwargs.get("experience", exp(60, 60)),
        work_entries=kwargs.get("entries", []),
        job=job or requirements(experience_min=3),
        config=kwargs.get("config", CONFIG),
    )


def test_overall_is_the_weighted_sum_of_the_components() -> None:
    result = _score(similarity=0.705)  # semantic 70
    assert (result.semantic, result.skills, result.experience) == (70.0, 100.0, 100.0)
    assert result.overall == pytest.approx(0.6 * 70 + 0.3 * 100 + 0.1 * 100)
    components = result.details["components"]
    assert components["semantic"]["contribution"] == 42.0
    assert result.details["data_completeness"] == 1.0
    assert result.details["label"] == "strong"


def test_unknown_components_count_as_neutral_never_perfect() -> None:
    job = requirements(required_skills=[], mentioned_skills=[], experience_min=None)
    result = _score(similarity=0.90, job=job)  # semantic 100
    assert result.skills is None and result.experience is None
    assert result.overall == pytest.approx(0.6 * 100 + 0.3 * 50 + 0.1 * 50)
    assert result.overall < 100
    assert result.details["unknown_components"] == ["skills", "experience"]
    assert result.details["data_completeness"] == 0.6


def test_unknown_components_cannot_lift_an_unrelated_job() -> None:
    job = requirements(required_skills=[], mentioned_skills=[], experience_min=None)
    result = _score(similarity=0.25, job=job)  # semantic 0
    assert result.overall == 0.0
    assert result.details["unknown_component_value"] == 0.0


def test_missing_profile_data_does_not_produce_a_high_score() -> None:
    result = _score(skills=CandidateSkills(), experience=exp(0, None, entries=0))
    assert result.skills == 0.0
    assert result.experience is None
    assert result.overall < 60


def test_scores_are_deterministic_and_explained() -> None:
    first, second = _score(), _score()
    assert first.overall == second.overall
    assert first.details == second.details
    assert first.details["explanation"][0].startswith("Your profile reads as closely related")
    assert any("2 of 2 required skills" in line for line in first.details["explanation"])
    assert any("3+ years" in line and "meets" in line for line in first.details["explanation"])


def test_relevant_roles_are_listed_from_shared_skills_or_title_words() -> None:
    entries = [
        role("2020-01", "2022-12", job_title="Backend Engineer", technologies=["Python"]),
        role("2018-01", "2019-12", job_title="Barista"),
    ]
    result = _score(entries=entries)
    roles = result.details["experience"]["relevant_roles"]
    assert [item["job_title"] for item in roles] == ["Backend Engineer"]
    assert roles[0]["shared_skills"] == ["Python"]
    assert roles[0]["shared_title_terms"] == ["backend"]


def test_changing_the_weights_changes_the_scoring_version() -> None:
    assert MatchingConfig().version == MatchingConfig().version
    assert MatchingConfig(weight_semantic=0.5, weight_skills=0.4).version != MatchingConfig().version


def test_settings_reject_weights_that_do_not_add_up_to_one() -> None:
    base = {"database_url": "sqlite://", "jwt_secret_key": "x" * 40}
    with pytest.raises(ValidationError, match="must equal 1"):
        Settings(**base, match_weight_semantic=0.7, match_weight_skills=0.3, match_weight_experience=0.1)
    with pytest.raises(ValidationError, match="CEILING"):
        Settings(**base, match_semantic_floor=0.8, match_semantic_ceiling=0.5)
