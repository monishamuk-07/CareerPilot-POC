"""ATS scoring engine: pure functions, no database, no LLM."""

import pytest

from app.ats.jd_analysis import analyze_job_description
from app.ats.schemas import DomainTerm, EducationRequirement, ExperienceRequirement, JDRequirements
from app.ats.scoring import AtsConfig, WeightError, assess_keywords, score_resume
from app.ats.structure import run_structure_checks
from app.tests.ats_factories import JD_TEXT, TODAY, facts, profile_data
from app.tests.resume_factories import SAMPLE_RESUME_TEXT, valid_llm_answer

CONFIG = AtsConfig()


def _score(jd: JDRequirements, resume_facts=None, jd_text: str = "", config: AtsConfig = CONFIG):  # type: ignore[no-untyped-def]
    resume_facts = resume_facts or facts()
    checks = run_structure_checks(resume_facts, TODAY)
    return score_resume(jd=jd, jd_text=jd_text, facts=resume_facts, checks=checks, today=TODAY, config=config)


def _jd(**values) -> JDRequirements:  # type: ignore[no-untyped-def]
    values.setdefault("technical_keywords", list(dict.fromkeys(
        values.get("required_skills", []) + values.get("preferred_skills", [])
    )))
    return JDRequirements(**values)


# --------------------------------------------------------------------------- weights
def test_default_weights_match_the_specification_and_add_up_to_one() -> None:
    assert CONFIG.weights() == {"keywords": 0.30, "skills": 0.25, "experience": 0.20, "relevance": 0.15,
                                "structure": 0.10}


@pytest.mark.parametrize(
    "weights",
    [
        {"weight_keywords": 0.5},  # sum 1.2
        {"weight_keywords": 0.2},  # sum 0.9
        {"weight_keywords": -0.1, "weight_skills": 0.65},
        {"weight_keywords": 1.1, "weight_skills": 0.0, "weight_experience": 0.0, "weight_relevance": 0.0,
         "weight_structure": -0.1},
    ],
)
def test_invalid_weights_are_rejected(weights: dict[str, float]) -> None:
    with pytest.raises(WeightError):
        AtsConfig(**weights)


def test_custom_weights_are_applied_and_change_the_version() -> None:
    jd = _jd(required_skills=["Python", "Rust"])
    custom = AtsConfig(weight_keywords=0.6, weight_skills=0.1, weight_experience=0.1, weight_relevance=0.1,
                       weight_structure=0.1)
    assert custom.version != CONFIG.version
    result = _score(jd, config=custom)
    assert result.components["keywords"].weight == 0.6
    assert result.components["keywords"].contribution == pytest.approx(0.6 * 50.0)


def test_settings_reject_weights_that_do_not_add_up(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings

    monkeypatch.setenv("ATS_WEIGHT_KEYWORDS", "0.5")
    with pytest.raises(ValueError, match="must equal 1"):
        Settings()  # type: ignore[call-arg]


# --------------------------------------------------------------------------- keywords
def test_required_keyword_coverage_counts_found_required_keywords() -> None:
    jd = _jd(required_skills=["Python", "PostgreSQL", "Rust", "Elixir"])
    result = _score(jd)
    assert result.components["keywords"].score == 50.0
    assert {item.keyword: item.match_type for item in result.keywords} == {
        "Python": "exact", "PostgreSQL": "exact", "Rust": "missing", "Elixir": "missing"
    }


def test_preferred_keywords_do_not_change_required_coverage() -> None:
    base = _score(_jd(required_skills=["Python", "Rust"]))
    with_preferred = _score(_jd(required_skills=["Python", "Rust"], preferred_skills=["Elixir", "Haskell"]))
    assert base.components["keywords"].score == with_preferred.components["keywords"].score == 50.0
    preferred = [item for item in with_preferred.keywords if item.importance == "preferred"]
    assert [item.keyword for item in preferred] == ["Elixir", "Haskell"]


def test_preferred_keywords_are_used_when_no_required_keywords_exist() -> None:
    result = _score(_jd(preferred_skills=["Python", "Rust"]))
    assert result.keyword_basis == "preferred"
    assert result.components["keywords"].score == 50.0


def test_mentioned_skills_are_used_without_a_requirements_section() -> None:
    result = _score(_jd(technical_keywords=["Python", "Rust", "Go"]))
    assert result.keyword_basis == "mentioned"
    assert {item.importance for item in result.keywords} == {"mentioned"}


def test_synonyms_are_normalised_to_one_keyword_with_full_credit() -> None:
    resume = SAMPLE_RESUME_TEXT.replace("Kubernetes", "K8s").replace("PostgreSQL", "Postgres")
    answer = valid_llm_answer()
    answer["skills"]["cloud_devops"] = ["AWS", "Docker", "K8s"]
    jd_text = "Requirements:\n- Kubernetes and PostgreSQL"
    result = _score(_jd(required_skills=["Kubernetes", "PostgreSQL"]), facts(resume, data=profile_data(answer)),
                    jd_text=jd_text)
    types = {item.keyword: item.match_type for item in result.keywords}
    assert types == {"Kubernetes": "synonym", "PostgreSQL": "synonym"}
    assert result.components["keywords"].score == 100.0


def test_same_alias_in_job_and_resume_is_an_exact_match() -> None:
    resume = SAMPLE_RESUME_TEXT.replace("Kubernetes", "K8s")
    result = _score(_jd(required_skills=["Kubernetes"]), facts(resume), jd_text="Requirements:\n- K8s in production")
    assert result.keywords[0].match_type == "exact"


def test_equivalent_keywords_are_not_double_counted() -> None:
    jd_text = "Requirements:\n- Kubernetes (K8s)\n- Experience with k8s clusters\n- Python and python scripting"
    jd = analyze_job_description(jd_text, title="Platform Engineer")
    assert jd.required_skills == ["Kubernetes", "Python"]
    keywords, _ = assess_keywords(jd, jd_text, facts())
    assert [item.keyword for item in keywords] == ["Kubernetes", "Python"]


def test_a_skill_in_both_lists_counts_once_as_required() -> None:
    keywords, _ = assess_keywords(_jd(required_skills=["Python"], preferred_skills=["Python", "Rust"]), "", facts())
    assert [(item.keyword, item.importance) for item in keywords] == [("Python", "required"), ("Rust", "preferred")]


def test_keyword_stuffing_does_not_raise_the_score() -> None:
    jd = _jd(required_skills=["Python", "Rust"])
    stuffed_text = SAMPLE_RESUME_TEXT + "\n" + " ".join(["Python"] * 60) + "\nGolang COBOL Fortran Haskell Erlang"
    normal = _score(jd)
    stuffed = _score(jd, facts(stuffed_text))
    assert stuffed.components["keywords"].score == normal.components["keywords"].score
    assert stuffed.components["skills"].score == normal.components["skills"].score
    assert stuffed.overall <= normal.overall
    repetition = next(c for c in run_structure_checks(facts(stuffed_text), TODAY) if c.id == "keyword_repetition")
    assert repetition.status == "warning" and "python" in repetition.details["repeated_terms"]


def test_irrelevant_skills_add_nothing() -> None:
    jd = _jd(required_skills=["Rust"])
    resume = SAMPLE_RESUME_TEXT + "\nAlso: COBOL, Fortran, Haskell, Erlang, Elixir, Clojure"
    assert _score(jd, facts(resume)).components["keywords"].score == 0.0


def test_domain_terms_match_exactly_contextually_or_not_at_all() -> None:
    jd = _jd(required_skills=["Python"], domain_terms=[
        DomainTerm(term="ETL", importance="required"),
        DomainTerm(term="billing service", importance="required"),
        DomainTerm(term="service billing platform", importance="required"),
        DomainTerm(term="HIPAA", importance="required"),
    ])
    resume = SAMPLE_RESUME_TEXT + "\n- Owned the platform for service and billing data."
    types = {item.keyword: item.match_type for item in _score(jd, facts(resume)).keywords}
    assert types == {"Python": "exact", "ETL": "exact", "billing service": "exact",
                     "service billing platform": "contextual", "HIPAA": "missing"}


def test_contextual_match_earns_half_credit() -> None:
    jd = _jd(domain_terms=[DomainTerm(term="service billing platform", importance="required")])
    resume = SAMPLE_RESUME_TEXT + "\n- Owned the platform for service and billing data."
    assert _score(jd, facts(resume)).components["keywords"].score == 50.0


# --------------------------------------------------------------------------- skills
def test_skill_alignment_rewards_demonstrated_skills_over_listed_ones() -> None:
    result = _score(_jd(required_skills=["Python", "Docker", "TypeScript"]))
    rows = {row["skill"]: row["evidence"] for row in result.skills["rows"]}
    assert rows == {"Python": "demonstrated", "Docker": "listed", "TypeScript": "listed"}
    assert result.components["skills"].score == pytest.approx(round(100 * (1 + 0.75 + 0.75) / 3, 1))


def test_summary_only_skill_gets_half_credit() -> None:
    answer = valid_llm_answer()
    answer["summary"] = "Backend engineer who likes Rust."
    resume = SAMPLE_RESUME_TEXT.replace(
        "Backend engineer with 6 years of experience building data platforms in Python.",
        "Backend engineer who likes Rust.",
    )
    result = _score(_jd(required_skills=["Rust"]), facts(resume, data=profile_data(answer)))
    assert result.skills["rows"][0]["evidence"] == "summary_only"
    assert result.components["skills"].score == 50.0


def test_required_and_preferred_skills_split_80_20() -> None:
    result = _score(_jd(required_skills=["Python"], preferred_skills=["Rust"]))
    assert result.skills["basis"] == "required_and_preferred"
    assert result.components["skills"].score == 80.0


# --------------------------------------------------------------------------- experience
def test_experience_meets_requirement() -> None:
    result = _score(_jd(required_skills=["Python"], experience=ExperienceRequirement(min_years=5)))
    assert result.components["experience"].score == 100.0
    assert result.experience["years"]["fit"] == "meets"


def test_experience_below_requirement_scales_down() -> None:
    result = _score(_jd(required_skills=["Python"], experience=ExperienceRequirement(min_years=20)))
    score = result.components["experience"].score
    assert score is not None and 0 < score < 50
    assert result.experience["years"]["fit"] == "below"


def test_no_work_experience_scores_zero_not_unknown() -> None:
    answer = valid_llm_answer()
    answer["work_experience"] = []
    result = _score(_jd(required_skills=["Python"], experience=ExperienceRequirement(min_years=3)),
                    facts(data=profile_data(answer)))
    assert result.components["experience"].score == 0.0


def test_education_requirement_counts_for_a_quarter() -> None:
    jd = _jd(required_skills=["Python"], experience=ExperienceRequirement(min_years=20), education=[
        EducationRequirement(level="doctorate", text="PhD in Physics", importance="required")
    ])
    result = _score(jd)
    assert result.experience["education"]["status"] == "below"
    years = result.experience["years"]["score"]
    assert result.components["experience"].score == pytest.approx(round(0.75 * years, 1))


def test_unknown_experience_part_does_not_inflate_the_component() -> None:
    """Text-only resume: years cannot be measured, so they count as the unknown value, not ignored."""
    jd = _jd(required_skills=["Python", "Rust"], experience=ExperienceRequirement(min_years=3), education=[
        EducationRequirement(level="bachelor", text="Bachelor's degree", importance="required")
    ])
    result = _score(jd, facts(extraction=False))
    assert result.experience["education"]["status"] == "meets"
    # 0.75 * min(50, keyword coverage 50) + 0.25 * 100
    assert result.components["experience"].score == pytest.approx(0.75 * 50 + 25)


# --------------------------------------------------------------------------- relevance and structure
def test_project_and_responsibility_relevance() -> None:
    jd = _jd(required_skills=["Python"], responsibilities=[
        "Build ETL pipelines in Python processing millions of records",
        "Mentor junior engineers",
        "Negotiate supplier contracts for the warehouse",
    ])
    rows = {row["responsibility"]: row["status"] for row in _score(jd).relevance["rows"]}
    assert rows["Build ETL pipelines in Python processing millions of records"] == "covered"
    assert rows["Mentor junior engineers"] == "covered"
    assert rows["Negotiate supplier contracts for the warehouse"] == "missing"


def test_structure_score_is_100_for_a_complete_resume() -> None:
    assert _score(_jd(required_skills=["Python"])).components["structure"].score == 100.0


# --------------------------------------------------------------------------- missing data and totals
def test_missing_job_information_never_scores_above_keyword_coverage() -> None:
    jd = _jd(required_skills=["Python", "Rust", "Elixir", "Haskell"])  # no experience, responsibilities
    result = _score(jd)
    assert result.components["keywords"].score == 25.0
    assert result.unknown_components == ["experience", "relevance"]
    assert result.unknown_component_value == 25.0
    assert result.data_completeness == pytest.approx(0.65)
    expected = 0.30 * 25 + 0.25 * result.components["skills"].score + 0.20 * 25 + 0.15 * 25 + 0.10 * 100
    assert result.overall == pytest.approx(round(expected, 1))


def test_unknown_components_are_capped_at_the_neutral_value() -> None:
    result = _score(_jd(required_skills=["Python"]))
    assert result.components["keywords"].score == 100.0
    assert result.unknown_component_value == 50.0


def test_full_example_is_deterministic_and_explained() -> None:
    jd = analyze_job_description(JD_TEXT)
    first = _score(jd, jd_text=JD_TEXT)
    second = _score(jd, jd_text=JD_TEXT)
    assert first.overall == second.overall and first.keywords == second.keywords
    assert 0 <= first.overall <= 100 and first.label in {"strong", "good", "fair", "low"}
    assert all(component.explanation for component in first.components.values())
    contributions = sum(component.contribution for component in first.components.values())
    assert contributions == pytest.approx(first.overall, abs=0.1)
    # "Kafka or AWS" is one requirement, met by AWS.
    assert {item.keyword for item in first.keywords if item.match_type == "missing"} == {"HIPAA"}
