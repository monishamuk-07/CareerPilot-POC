"""ATS scoring on realistic resumes and job descriptions (AI/ML, backend, data, frontend, unrelated)."""

import re
from typing import Any

import pytest

from app.ats.jd_analysis import analyze_job_description
from app.ats.schemas import DomainTerm, JDRequirements
from app.ats.scoring import AtsConfig
from app.tests.ats_factories import facts, profile_data
from app.tests.ats_scenarios import (
    BACKEND_JD,
    DATA_JD,
    FRONTEND_JD,
    JDS,
    RESUMES,
    analyse,
    resume_facts,
)

OWN_ROLE = {"ml": "ml", "backend": "backend", "data": "data", "frontend": "frontend"}


def _variant(name: str, *, text_edit: Any = None, answer_edit: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
    text, answer = RESUMES[name]
    text = text_edit(text) if text_edit else text
    answer = answer | (answer_edit or {})
    return facts(text, data=profile_data(answer, full_name=answer["full_name"]))


def _without_section(text: str, heading: str) -> str:
    kept, skipping = [], False
    for line in text.splitlines():
        if line.strip().isupper() and len(line.strip()) < 20:
            skipping = line.strip() == heading
        if not skipping:
            kept.append(line)
    return "\n".join(kept) + "\n"


# --------------------------------------------------------------------------- ranking
@pytest.mark.parametrize("resume", list(RESUMES))
def test_each_resume_scores_highest_on_its_own_role(resume: str) -> None:
    scores = {jd: analyse(resume, jd).overall for jd in JDS}
    own = scores.pop(OWN_ROLE[resume])
    assert own >= 75 and analyse(resume, OWN_ROLE[resume]).label == "strong"
    assert own - max(scores.values()) >= 30


@pytest.mark.parametrize("resume", list(RESUMES))
def test_unrelated_job_scores_low_and_gets_no_experience_credit(resume: str) -> None:
    result = analyse(resume, "unrelated")
    assert result.label == "low" and result.overall <= 15
    assert result.components["keywords"].score == 0
    assert result.experience["years"]["fit"] == "unrelated"
    assert "not counted toward it" in " ".join(result.components["experience"].explanation)
    # Not assessable: it counts as the unknown value, min(50, keyword score 0) = 0.
    assert "experience" in result.unknown_components and result.unknown_component_value == 0
    assert result.components["experience"].contribution == 0


# --------------------------------------------------------------------------- keywords
def test_required_keywords_drive_the_keyword_component_and_preferred_do_not() -> None:
    result = analyse("backend", "backend")
    keywords = result.components["keywords"]
    assert keywords.score == 100.0
    assert "6 of 6 required keywords" in keywords.explanation[0]
    # Same job with an extra preferred skill the candidate lacks: keyword coverage is unchanged.
    extra = BACKEND_JD.replace("- Golang\n", "- Golang\n- Scala\n")
    assert analyse("backend", extra, jd_text=extra).components["keywords"].score == 100.0
    assert analyse("backend", extra, jd_text=extra).components["skills"].score < result.components["skills"].score


def test_exact_and_synonym_matches() -> None:
    jd_text = BACKEND_JD.replace("PostgreSQL and Kafka", "Postgres and Kafka").replace("Docker and Kubernetes",
                                                                                     "Docker and K8s")
    by_name = {item.keyword: item for item in analyse("backend", jd_text, jd_text=jd_text).keywords}
    assert by_name["Java"].match_type == "exact"
    assert by_name["PostgreSQL"].match_type == "synonym" and by_name["PostgreSQL"].credit == 1.0
    assert by_name["Kubernetes"].match_type == "synonym"


def test_contextual_domain_terms_earn_half_credit() -> None:
    jd = JDRequirements(job_title="Payments engineer",
                        domain_terms=[DomainTerm(term="payment events", importance="required"),
                                      DomainTerm(term="PCI DSS", importance="required")])
    by_name = {item.keyword: item for item in analyse("backend", jd).keywords}
    assert (by_name["payment events"].match_type, by_name["payment events"].credit) == ("contextual", 0.5)
    assert by_name["PCI DSS"].match_type == "missing"


def test_either_or_skills_are_one_requirement() -> None:
    jd = analyze_job_description(DATA_JD)
    assert jd.alternatives == [["Snowflake", "BigQuery"]]
    met = analyse("data", "data")
    assert "BigQuery" not in {item.keyword for item in met.keywords}
    assert met.components["keywords"].score == 100.0
    # A candidate with neither sees one missing requirement, named with both options.
    missing = [item.keyword for item in analyse("frontend", "data").keywords if item.match_type == "missing"]
    assert "Snowflake or BigQuery" in missing and "BigQuery" not in missing
    # "and" lists are not alternatives.
    assert analyze_job_description(FRONTEND_JD).alternatives == [["Jest", "Cypress"]]
    assert ["JavaScript", "TypeScript", "React"] not in analyze_job_description(FRONTEND_JD).alternatives


def test_keyword_repetition_and_duplicates_are_not_rewarded() -> None:
    base = analyse("frontend", "frontend")
    stuffed = _variant("frontend", text_edit=lambda text: text + "KEYWORDS\n" + "React TypeScript Jest " * 40 + "\n")
    stuffed_result = analyse(stuffed, "frontend")
    assert stuffed_result.components["keywords"].score == base.components["keywords"].score
    assert stuffed_result.overall <= base.overall  # the repetition check can only lower the structure score
    repeated = FRONTEND_JD.replace("- Solid HTML and CSS", "- Solid HTML and CSS\n- React, React and more React")
    assert [item.keyword for item in analyse("frontend", repeated, jd_text=repeated).keywords].count("React") == 1


def test_skills_shown_in_experience_score_higher_than_listed_ones() -> None:
    demonstrated = analyse("frontend", "frontend").components["skills"].score
    listed_only = _variant("frontend", text_edit=lambda text: text.replace(
        "- Wrote Jest and Testing Library tests, raising coverage to 85%.",
        "- Wrote automated tests, raising coverage to 85%.",
    ), answer_edit={"work_experience": [
        RESUMES["frontend"][1]["work_experience"][0] | {
            "responsibilities": ["Built a React and TypeScript design system used by 6 product teams.",
                                 "Migrated the marketing site to Next.js, improving Lighthouse performance from 62 to 95.",
                                 "Wrote automated tests, raising coverage to 85%."],
            "technologies": ["React", "TypeScript", "Next.js"]},
        RESUMES["frontend"][1]["work_experience"][1],
    ]})
    result = analyse(listed_only, "frontend")
    rows = {row["skill"]: row["evidence"] for row in result.skills["rows"]}
    assert rows["Jest or Cypress" if "Jest or Cypress" in rows else "Jest"] == "listed"
    assert result.components["skills"].score < demonstrated
    assert result.components["keywords"].score == analyse("frontend", "frontend").components["keywords"].score


# --------------------------------------------------------------------------- experience, relevance, structure
def test_experience_alignment() -> None:
    assert analyse("ml", "ml").experience["years"]["fit"] == "meets"
    senior = JDS["ml"].replace("3+ years", "12+ years")
    below = analyse("ml", senior, jd_text=senior)
    assert below.experience["years"]["fit"] == "below" and below.components["experience"].score < 100
    # Master's required: the backend developer's bachelor is below it.
    assert analyse("backend", "ml").experience["education"]["status"] == "below"


def test_project_and_responsibility_relevance() -> None:
    rows = {row["responsibility"]: row["status"] for row in analyse("ml", "ml").relevance["rows"]}
    assert rows["Train and deploy deep learning models for computer vision"] == "covered"
    assert analyse("frontend", "ml").components["relevance"].score == 0


def test_structure_reflects_resume_quality() -> None:
    assert analyse("data", "data").components["structure"].score == 100.0
    poor = _variant("data", text_edit=lambda text: re.sub(r".*@.*\n", "", text).replace("SKILLS\n", ""))
    assert analyse(poor, "data").components["structure"].score < 100.0


# --------------------------------------------------------------------------- missing information never helps
REMOVALS = {
    "text_only": None,
    "no_projects": ("PROJECTS", {"projects": []}),
    "no_education": ("EDUCATION", {"education": []}),
    "no_summary": ("SUMMARY", {}),
    "no_skills": ("SKILLS", "skills"),
}


@pytest.mark.parametrize("resume", list(RESUMES))
@pytest.mark.parametrize("jd", list(JDS))
@pytest.mark.parametrize("removal", list(REMOVALS) + ["no_contact", "no_dates"])
def test_removing_resume_information_never_raises_the_score(resume: str, jd: str, removal: str) -> None:
    full = analyse(resume, jd).overall
    text, answer = RESUMES[resume]
    if removal == "text_only":
        reduced = resume_facts(resume, extraction=False)
    elif removal == "no_contact":
        reduced = _variant(resume, text_edit=lambda value: re.sub(r".*@.*\n", "", value, count=1))
    elif removal == "no_dates":
        reduced = _variant(
            resume,
            text_edit=lambda value: re.sub(r", [A-Z][a-z]{2} \d{4} - (Present|[A-Z][a-z]{2} \d{4})", "", value),
            answer_edit={"work_experience": [entry | {"start_date": None, "end_date": None}
                                             for entry in answer["work_experience"]]},
        )
    else:
        heading, edit = REMOVALS[removal]  # type: ignore[misc]
        if edit == "skills":
            edit = {"skills": {group: [] for group in answer["skills"]}}
        reduced = _variant(resume, text_edit=lambda value: _without_section(value, heading), answer_edit=edit)
    assert analyse(reduced, jd).overall <= full


# --------------------------------------------------------------------------- determinism and weights
@pytest.mark.parametrize("resume", list(RESUMES))
def test_same_inputs_always_give_the_same_result(resume: str) -> None:
    first = analyse(resume, OWN_ROLE[resume])
    for _ in range(3):
        again = analyse(resume, OWN_ROLE[resume])
        assert again.overall == first.overall and again.keywords == first.keywords
        assert {name: c.score for name, c in again.components.items()} == {
            name: c.score for name, c in first.components.items()}


def test_custom_weights_change_the_estimate_predictably() -> None:
    keywords_only = AtsConfig(weight_keywords=1.0, weight_skills=0.0, weight_experience=0.0, weight_relevance=0.0,
                              weight_structure=0.0)
    result = analyse("frontend", "frontend", config=keywords_only)
    assert result.overall == result.components["keywords"].score
