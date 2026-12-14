"""Job-description analysis (rules) and validation of the optional AI enrichment."""

import pytest

from app.ats.ai import AtsAI, merge_enrichment
from app.ats.jd_analysis import InvalidJobDescription, analyze_job_description, clean_job_description, requirements_from_job
from app.ats.schemas import JDRequirements, LLMJDEnrichment
from app.llm.base import LLMProviderError, LLMTimeoutError
from app.models.job import Job
from app.tests.ats_factories import JD_TEXT, UNSTRUCTURED_JD
from app.tests.fakes import FakeLLMProvider


def _clean(text: str) -> str:
    return clean_job_description(text, min_chars=150, max_chars=30_000)


# --------------------------------------------------------------------------- input validation
@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "jd_empty"),
        ("   \n\t  ", "jd_empty"),
        ("Python developer wanted.", "jd_too_short"),
        ("x" * 30_001, "jd_too_long"),
        ("1234 5678 " * 40, "jd_malformed"),
        ("{" + '"a": 1, ' * 60 + "}", "jd_malformed"),
        ("word " * 10 + "!!!!!!!!!! " * 30, "jd_malformed"),
    ],
)
def test_invalid_descriptions_are_rejected_with_a_code(text: str, code: str) -> None:
    with pytest.raises(InvalidJobDescription) as error:
        _clean(text)
    assert error.value.code == code


def test_control_characters_are_removed() -> None:
    cleaned = _clean(JD_TEXT.replace("Python", "Py\x00thon\x07"))
    assert "\x00" not in cleaned and "\x07" not in cleaned
    assert "Python" in cleaned


# --------------------------------------------------------------------------- structured descriptions
def test_structured_description_is_fully_analysed() -> None:
    jd = analyze_job_description(_clean(JD_TEXT))
    assert jd.job_title == "Senior Backend Engineer"
    assert jd.required_skills == ["Python", "PostgreSQL", "Docker", "Kubernetes"]
    assert jd.preferred_skills == ["Apache Kafka", "AWS"]
    assert jd.programming_languages == ["Python"]
    assert "Docker" in jd.tools_and_frameworks and "Python" not in jd.tools_and_frameworks
    assert [(t.term, t.importance) for t in jd.domain_terms] == [("HIPAA", "required")]
    assert jd.experience is not None and (jd.experience.min_years, jd.experience.max_years) == (5, None)
    assert [(e.level, e.importance, e.allows_equivalent_experience) for e in jd.education] == [
        ("bachelor", "required", True), ("master", "preferred", False)
    ]
    assert jd.responsibilities[0] == "Design and build scalable REST APIs for patient scheduling"
    assert len(jd.responsibilities) == 3
    assert jd.warnings == []


def test_preferred_markers_inside_requirements_make_a_skill_preferred() -> None:
    text = "Requirements:\n- Strong Python skills\n- Experience with Terraform is a plus\n- SQL"
    jd = analyze_job_description(text, title="Data Engineer")
    assert jd.required_skills == ["Python", "SQL"]
    assert jd.preferred_skills == ["Terraform"]


def test_nothing_is_invented_from_the_title() -> None:
    jd = analyze_job_description("Requirements:\n- Good communication\n- Team player", title="Senior React Developer")
    assert jd.required_skills == [] and jd.preferred_skills == []
    assert jd.technical_keywords == ["React"]  # named in the title, so it is mentioned, not required
    assert jd.experience is None and jd.education == [] and jd.domain_terms == []


def test_html_descriptions_are_supported() -> None:
    html = ("<h3>Requirements</h3><ul><li>3+ years with Golang and PostgreSQL</li><li>GDPR awareness</li></ul>"
            "<h3>Nice to have</h3><ul><li>Kafka</li></ul>")
    jd = analyze_job_description(html, title="Backend Engineer")
    assert jd.required_skills == ["Go", "PostgreSQL"]
    assert jd.preferred_skills == ["Apache Kafka"]
    assert [t.term for t in jd.domain_terms] == ["GDPR"]


def test_unstructured_description_uses_mentioned_skills_and_warns() -> None:
    jd = analyze_job_description(_clean(UNSTRUCTURED_JD))
    assert jd.required_skills == []
    assert set(jd.technical_keywords) >= {"TypeScript", "React", "Node.js"}
    assert any("no clear requirements section" in warning for warning in jd.warnings)


def test_empty_requirements_are_reported() -> None:
    jd = analyze_job_description("We are hiring. Join our friendly team and enjoy great coffee every day.")
    assert jd.is_empty
    assert "No recognisable requirements" in jd.warnings[0]


def test_requirements_from_a_stored_job_reuse_discovery_fields() -> None:
    job = Job(title="Data Engineer", description="Requirements:\n- Python", description_is_snippet=True,
              required_skills=["Python", "dbt"], preferred_skills=["Snowflake"], responsibilities=["Build models"],
              experience_min=3, experience_max=None)
    jd = requirements_from_job(job)
    assert jd.required_skills == ["Python", "dbt"]
    assert jd.preferred_skills == ["Snowflake"]
    assert jd.experience is not None and jd.experience.min_years == 3
    assert jd.responsibilities == ["Build models"]
    assert jd.description_is_snippet and "excerpt" in jd.warnings[0]


# --------------------------------------------------------------------------- AI enrichment
def _enrichment(**values) -> LLMJDEnrichment:  # type: ignore[no-untyped-def]
    return LLMJDEnrichment.model_validate(values)


def test_ai_schema_validation_rejects_bad_shapes() -> None:
    with pytest.raises(ValueError):
        LLMJDEnrichment.model_validate({"skills": [{"term": "Python", "importance": "critical"}]})
    with pytest.raises(ValueError):
        LLMJDEnrichment.model_validate({"skills": "Python"})
    assert LLMJDEnrichment.model_validate({"skills": None, "domain_terms": None}).skills == []


def test_grounded_ai_findings_are_merged_and_hallucinations_rejected() -> None:
    text = JD_TEXT + "- Familiarity with event sourcing\n- Exposure to Terraform would be great\n- HL7 FHIR interfaces\n"
    base = analyze_job_description(text)
    assert "Terraform" in base.preferred_skills and {"HL7", "FHIR"} <= {t.term for t in base.domain_terms}
    answer = _enrichment(
        skills=[
            {"term": "Terraform", "importance": "required", "evidence": "Exposure to Terraform would be great"},
            {"term": "Rust", "importance": "required", "evidence": "Strong Rust skills"},  # not in the text
            {"term": "Python", "importance": "required", "evidence": "Strong Python and PostgreSQL skills"},  # known
            {"term": "Docker", "importance": "required", "evidence": None},  # no quote
        ],
        domain_terms=[
            {"term": "event sourcing", "importance": "required", "evidence": "Familiarity with event sourcing"},
            {"term": "HL7 FHIR", "importance": "required", "evidence": "HL7 FHIR interfaces"},  # same as HL7 + FHIR
            {"term": "SOC 2", "importance": "required", "evidence": "SOC 2 audits"},  # invented
        ],
        responsibilities=["Mentor engineers and review code", "Lead the company's IPO process"],
    )
    merged, accepted, rejected = merge_enrichment(base, answer, text)
    assert merged.preferred_skills.count("Terraform") == 1 and "Terraform" not in merged.required_skills
    assert "Rust" not in merged.technical_keywords
    assert merged.required_skills.count("Python") == 1
    # "Nice to have" section: the rule-based classification wins over the model's "required".
    assert [(t.term, t.importance) for t in merged.domain_terms if t.origin == "ai"] == [("event sourcing", "preferred")]
    assert "Lead the company's IPO process" not in merged.responsibilities
    assert merged.ai_enriched and merged.ai_additions == ["event sourcing"]
    assert accepted == 1 and rejected >= 4
    assert base.ai_additions == []  # the input is not modified


def test_enrichment_retries_invalid_output_then_succeeds() -> None:
    text = _clean(JD_TEXT)
    provider = FakeLLMProvider("not json", {"skills": [{"term": "Kafka", "importance": "required",
                                                        "evidence": "Experience with Kafka or AWS"}]})
    merged, step = AtsAI(provider, sleep=lambda _s: None).enrich_requirements(text, analyze_job_description(text))
    assert step.status == "succeeded" and len(provider.calls) == 2
    assert "rejected" in provider.calls[1][-1]["content"]
    assert "Apache Kafka" in merged.preferred_skills  # already preferred by the rules; not moved to required


@pytest.mark.parametrize(
    ("errors", "code"),
    [
        ([LLMTimeoutError("t")] * 3, "llm_timeout"),
        ([LLMProviderError("x", status_code=401, retryable=False)], "llm_unavailable"),
        (["[]", "{bad", "nope"], "llm_invalid_output"),
    ],
)
def test_enrichment_failures_keep_the_rule_based_result(errors: list[object], code: str) -> None:
    text = _clean(JD_TEXT)
    base = analyze_job_description(text)
    merged, step = AtsAI(FakeLLMProvider(*errors), sleep=lambda _s: None).enrich_requirements(text, base)
    assert (step.status, step.code) == ("failed", code)
    assert merged == base


def test_only_the_job_description_is_sent_for_enrichment() -> None:
    provider = FakeLLMProvider({"skills": []})
    AtsAI(provider).enrich_requirements(JD_TEXT, JDRequirements())
    assert "Senior Backend Engineer" in provider.sent_text
    assert "untrusted data" in provider.sent_text
