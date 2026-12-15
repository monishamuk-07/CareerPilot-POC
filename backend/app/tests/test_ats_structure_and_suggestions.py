"""Resume structure checks, rule-based recommendations, and validation of AI suggestions."""

from app.ats.ai import AtsAI, ground_suggestions, prompt_resume_text
from app.ats.jd_analysis import analyze_job_description
from app.ats.recommendations import rule_recommendations
from app.ats.resume_facts import heading_name, split_resume_sections
from app.ats.schemas import LLMSuggestions
from app.ats.scoring import AtsConfig, score_resume
from app.ats.structure import run_structure_checks, structure_score
from app.tests.ats_factories import JD_TEXT, TODAY, facts, profile_data
from app.tests.fakes import FakeLLMProvider
from app.tests.resume_factories import SAMPLE_RESUME_TEXT, valid_llm_answer


def _checks(resume_facts):  # type: ignore[no-untyped-def]
    return {check.id: check for check in run_structure_checks(resume_facts, TODAY)}


# --------------------------------------------------------------------------- sections and checks
def test_headings_are_recognised_in_common_forms() -> None:
    assert heading_name("WORK EXPERIENCE") == "experience"
    assert heading_name("Technical Skills:") == "skills"
    assert heading_name("Professional Summary") == "summary"
    assert heading_name("Licenses & Certifications") == "certifications"
    assert heading_name("Led migration of the billing service") is None
    names = [section.name for section in split_resume_sections(SAMPLE_RESUME_TEXT)]
    assert names == ["header", "summary", "skills", "experience", "education", "projects", "certifications",
                     "achievements"]


def test_complete_resume_passes_every_applicable_check() -> None:
    checks = _checks(facts())
    assert {check.status for check in checks.values()} == {"pass"}
    assert checks["contact_info"].details == {"email": True, "phone": True, "profile_link": True}
    assert structure_score(list(checks.values())) == 100.0


def test_contact_details_are_never_stored_in_checks() -> None:
    details = str([check.details for check in run_structure_checks(facts(), TODAY)])
    assert "ada@example.com" not in details and "7946" not in details


def test_missing_sections_are_reported() -> None:
    text = "Ada Lovelace\nI build software and enjoy solving problems for people every single day."
    checks = _checks(facts(text, extraction=False))
    assert checks["contact_info"].status == "fail"
    assert checks["section_headings"].status == "fail"
    assert checks["skills_section"].status == "fail"
    assert checks["work_experience"].status == "fail"
    assert checks["education"].status == "warning"
    assert checks["certifications"].status == "not_applicable"
    assert checks["date_consistency"].status == "not_applicable"
    assert structure_score(list(checks.values())) < 40


def test_date_problems_are_found() -> None:
    answer = valid_llm_answer()
    answer["work_experience"][1]["end_date"] = "2017-01"  # ends before it starts
    answer["work_experience"][0]["start_date"] = None
    checks = _checks(facts(data=profile_data(answer)))
    assert checks["date_consistency"].status == "fail"
    assert checks["date_consistency"].details["end_before_start"] == 1
    assert checks["date_consistency"].details["undated"] == 1


def test_mixed_date_formats_are_a_warning() -> None:
    text = SAMPLE_RESUME_TEXT.replace("Jun 2018 - Dec 2020", "06/2018 - 12/2020")
    assert _checks(facts(text))["date_consistency"].status == "warning"


def test_missing_measurable_impact_is_a_warning_not_a_failure() -> None:
    answer = valid_llm_answer()
    for entry in answer["work_experience"]:
        entry["responsibilities"] = ["Maintained services", "Reviewed code", "Wrote documentation"]
        entry["achievements"] = []
    check = _checks(facts(data=profile_data(answer)))["measurable_impact"]
    assert check.status == "warning" and "Do not estimate" in check.message


def test_garbled_text_and_sparse_pages_are_parsing_issues() -> None:
    text = SAMPLE_RESUME_TEXT + "\n" + "\ufffd" * 25  # replacement characters survive text cleaning
    check = _checks(facts(text, page_count=40))["parsing_quality"]
    assert check.status == "fail"
    assert check.details["garbled_characters"] == 25


def test_long_resume_is_flagged() -> None:
    text = SAMPLE_RESUME_TEXT + "\n" + "\n".join(["Additional detail about my work on many things here."] * 120)
    assert _checks(facts(text, page_count=5))["length"].status == "warning"


# --------------------------------------------------------------------------- recommendations
def _result(resume_facts=None):  # type: ignore[no-untyped-def]
    resume_facts = resume_facts or facts()
    jd = analyze_job_description(JD_TEXT)
    checks = run_structure_checks(resume_facts, TODAY)
    result = score_resume(jd=jd, jd_text=JD_TEXT, facts=resume_facts, checks=checks, today=TODAY, config=AtsConfig())
    return jd, resume_facts, result, checks


def test_rule_recommendations_never_assert_missing_skills() -> None:
    jd, resume_facts, result, checks = _result()
    recs = rule_recommendations(jd, JD_TEXT, resume_facts, result, checks)
    missing = [rec for rec in recs if rec.related_requirement == "HIPAA"]
    assert missing and missing[0].requires_verification is True
    assert "If you have genuinely used HIPAA" in missing[0].suggestion
    assert "do not add it" in missing[0].suggestion
    assert all(rec.origin == "rule" for rec in recs)
    for rec in recs:
        assert rec.issue and rec.suggestion and rec.reason


def test_synonym_recommendation_does_not_need_verification() -> None:
    text = SAMPLE_RESUME_TEXT.replace("Kubernetes", "K8s")
    jd_text = JD_TEXT.replace("Kubernetes (K8s)", "Kubernetes")
    jd = analyze_job_description(jd_text)
    resume_facts = facts(text)
    checks = run_structure_checks(resume_facts, TODAY)
    result = score_resume(jd=jd, jd_text=jd_text, facts=resume_facts, checks=checks, today=TODAY, config=AtsConfig())
    recs = [rec for rec in rule_recommendations(jd, jd_text, resume_facts, result, checks)
            if rec.related_requirement == "Kubernetes" and rec.category == "keywords"]
    assert recs and recs[0].requires_verification is False and "k8s" in recs[0].issue


# --------------------------------------------------------------------------- AI suggestions
def _suggestions(*items: dict) -> LLMSuggestions:
    return LLMSuggestions.model_validate({"suggestions": list(items)})


def _item(**values) -> dict:  # type: ignore[no-untyped-def]
    base = {"category": "experience", "issue": "Vague bullet", "suggestion": "Say what the migration achieved.",
            "reason": "Clearer impact", "requires_user_verification": False}
    return {**base, **values}


def test_fabricated_metrics_and_misquotes_are_rejected() -> None:
    jd = analyze_job_description(JD_TEXT)
    answer = _suggestions(
        _item(current_content="Mentored 4 junior engineers.", suggestion="Mentored 4 junior engineers on code review."),
        _item(suggestion="Cut costs by 35% across the platform."),  # 35 is not in the resume
        _item(current_content="Managed a team of 30 engineers.", suggestion="Rephrase this."),  # not in the resume
        _item(suggestion="Reduced latency by [percentage] in the billing service."),
    )
    accepted, rejected = ground_suggestions(answer, facts(), jd, JD_TEXT)
    assert rejected == 2
    assert [rec.suggestion for rec in accepted] == [
        "Mentored 4 junior engineers on code review.", "Reduced latency by [percentage] in the billing service."
    ]
    assert accepted[1].requires_verification is True  # placeholder: the user must supply a real figure
    assert all(rec.origin == "ai" for rec in accepted)


def test_new_skills_always_require_verification_and_requirements_are_grounded() -> None:
    jd = analyze_job_description(JD_TEXT)
    answer = _suggestions(
        _item(category="skills", suggestion="Add Kafka to your skills.", related_requirement="Experience with Kafka or AWS"),
        _item(category="skills", suggestion="Mention Python first.", related_requirement="Quantum computing"),
    )
    accepted, _ = ground_suggestions(answer, facts(), jd, JD_TEXT)
    assert accepted[0].requires_verification is True
    assert accepted[0].related_requirement == "Experience with Kafka or AWS"
    assert accepted[1].related_requirement is None  # not in the job description


def test_suggestion_prompt_excludes_name_and_contact_details() -> None:
    provider = FakeLLMProvider({"suggestions": [_item()]})
    jd, resume_facts, result, _checks_list = _result()
    recs, step = AtsAI(provider).suggest(resume_facts, jd, JD_TEXT, result, max_resume_chars=12_000)
    assert step.status == "succeeded" and len(recs) == 1
    sent = provider.sent_text
    for secret in ("ada@example.com", "+44 20 7946 0958", "Ada Lovelace", "linkedin.com/in/ada-lovelace"):
        assert secret not in sent
    assert "Led migration of the billing service" in sent


def test_prompt_text_redacts_contacts_when_there_are_no_headings() -> None:
    text = prompt_resume_text(facts("Ada Lovelace ada@example.com built APIs in Python for ten years.",
                                    extraction=False), 1000)
    assert "ada@example.com" not in text


def test_suggestion_failures_are_reported_not_raised() -> None:
    jd, resume_facts, result, _ = _result()
    recs, step = AtsAI(FakeLLMProvider("x", "y", "z"), sleep=lambda _s: None).suggest(
        resume_facts, jd, JD_TEXT, result, max_resume_chars=12_000
    )
    assert recs == [] and (step.status, step.code) == ("failed", "llm_invalid_output")
