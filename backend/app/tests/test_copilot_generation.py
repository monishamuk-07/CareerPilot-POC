"""Grounded draft generation (app.copilot): facts, validation rules, generation with a fake LLM, rendering.

The central guarantee: nothing the facts do not support is presented as a fact about the candidate, and the
model never receives the candidate's name, contact details, the recipient's name or private notes.
"""

from datetime import date
from typing import Any

import pytest

from app.copilot.context import JobContext
from app.copilot.facts import CandidateFacts, facts_from_data
from app.copilot.generator import DraftGenerator, GenerationError
from app.copilot.interview_rules import rule_based_interview_prep
from app.copilot.render import render_text
from app.copilot.schemas import GenerationOptions
from app.copilot.validation import ValidationContext, check_text
from app.llm.base import LLMTimeoutError
from app.schemas.resume_extraction import CandidateProfileData
from app.services.experience import total_experience
from app.tests.ats_factories import profile_data
from app.tests.ats_scenarios import ML_JD, RESUMES
from app.tests.fakes import FakeLLMProvider

ML_TEXT, ML_ANSWER = RESUMES["ml"]
NAME = "Priya Raman"


def _data(**changes: Any) -> CandidateProfileData:
    data = profile_data(ML_ANSWER, full_name=NAME)
    data.personal.email = "priya.raman@example.com"
    data.personal.phone = "+44 7700 900123"
    data.personal.linkedin_url = "https://www.linkedin.com/in/priya-raman"
    data.personal.location = "London, UK"
    return data.model_copy(update=changes)


def _facts(data: CandidateProfileData | None = None) -> CandidateFacts:
    data = data or _data()
    experience = total_experience(data.work_experience, date(2026, 12, 15))
    return facts_from_data(data, total_years=experience.years if experience else None, source_resume="cv.pdf")


@pytest.fixture
def facts() -> CandidateFacts:
    return _facts()


@pytest.fixture
def job() -> JobContext:
    return JobContext.build("Machine Learning Engineer", "Northwind AI", ML_JD, missing_keywords=["JAX"])


def _s(text: str, *ids: str, kind: str = "claim") -> dict[str, Any]:
    return {"text": text, "fact_ids": list(ids), "kind": kind}


GOOD_LETTER = {"paragraphs": [
    {"sentences": [_s("I am applying for the Machine Learning Engineer role at Northwind AI.", kind="motivation")]},
    {"sentences": [
        _s("At Visionary AI Ltd I trained and deployed PyTorch computer vision models serving 3 million predictions "
           "per day.", "role-1", "role-1-b1"),
        _s("I built MLflow experiment tracking and a model registry for 12 data scientists.", "role-1-b2"),
        _s("I deployed models on Kubernetes with Docker on AWS, reducing inference cost by 35%.", "role-1-b3"),
    ]},
    {"sentences": [_s("I would welcome the chance to discuss how I can help your team.", kind="motivation")]},
]}
FABRICATED = [
    _s("I led a team of 15 engineers at Google.", "role-1"),
    _s("I have 12 years of experience with JAX and Rust.", "exp-total"),
    _s("I hold a PhD from Stanford.", "edu-1"),
    _s("I improved revenue by 40%.", "role-2-b1"),
    _s("I am an expert in everything this role needs."),
]


# --------------------------------------------------------------------------- facts
def test_facts_exclude_name_and_contact_details(facts: CandidateFacts) -> None:
    block = facts.prompt_block()
    # The location field ("London, UK") is never a fact; "University College London" (an institution) is.
    for private in (NAME, "Priya", "Raman", "priya.raman@example.com", "7700", "linkedin.com", "London, UK"):
        assert private not in block, private
    assert facts.full_name == NAME  # kept on the server for the signature only
    assert "[role-1-b1] Trained and deployed PyTorch computer vision models" in block
    assert "Data Scientist at Insight Analytics (2020-01 to 2022-02)" in block  # dates are not taken for phones
    assert "[exp-total] Total dated work experience: 7 years" in block
    assert {"PyTorch", "Kubernetes", "MLflow", "scikit-learn"} <= facts.skills


def test_identity_in_free_text_is_redacted() -> None:
    data = _data()
    data.achievements = ["Speaker at PyData as priya.raman (contact priya.raman@example.com)."]
    text = _facts(data).prompt_block()
    assert "priya" not in text.lower() and "[HANDLE]" in text and "[EMAIL]" in text


def test_fingerprint_follows_facts_not_the_name(facts: CandidateFacts) -> None:
    renamed = _facts(_data(personal=_data().personal.model_copy(update={"full_name": "P. Raman"})))
    assert renamed.fingerprint == facts.fingerprint
    data = _data()
    data.work_experience[0].responsibilities[0] = "Trained vision models."
    assert _facts(data).fingerprint != facts.fingerprint


def test_limited_keeps_the_most_important_facts(facts: CandidateFacts) -> None:
    small = facts.limited(400)
    assert small.facts[0].id == "exp-total" and len(small.prompt_block()) <= 400 + 4 * len(small.facts)
    assert small.ids < facts.ids


def test_empty_profile() -> None:
    assert facts_from_data(CandidateProfileData()).is_empty


# --------------------------------------------------------------------------- validation rules
@pytest.mark.parametrize(
    ("text", "ids", "kind", "reason"),
    [
        ("I trained and deployed PyTorch models serving 3 million predictions per day.", ["role-1-b1"], "claim", None),
        ("I have 5 years of experience in machine learning.", ["exp-total"], "claim", None),
        ("I cut inference cost by [percentage] with Kubernetes.", ["role-1-b3"], "claim", None),
        ("I am keen to learn JAX at Northwind AI.", [], "motivation", None),
        ("I would love to work with [RECIPIENT] and the team.", [], "motivation", None),
        # Invented numbers, employers, schools, skills, years and uncited claims.
        ("I trained models serving 5 million predictions per day.", ["role-1-b1"], "claim", "unsupported_number"),
        ("At Google I led a team of engineers.", ["role-1"], "claim", "unsupported_name"),
        ("I hold a PhD from Stanford.", ["edu-1"], "claim", "unsupported_name"),
        ("I have deep experience with JAX.", ["role-1"], "claim", "unsupported_name"),
        ("I have hands-on experience with jax in production.", ["role-1"], "claim", "unsupported_skill"),
        ("I wrote production services in Rust.", ["role-1"], "claim", "unsupported_name"),
        ("I wrote kafka streams pipelines for analytics.", ["role-1"], "claim", "unsupported_skill"),
        # Interview advice may not coach a claim the facts do not support.
        ("Say you have not used JAX yet and explain how your PyTorch work transfers.", [], "advice", None),
        ("Say you used JAX for 3 years.", [], "advice", "coached_claim"),
        ("Mention that you have worked with JAX at scale.", [], "advice", "coached_claim"),
        ("I have 9 years of experience in machine learning.", ["exp-total"], "claim", "overstated_years"),
        ("I have built many systems.", [], "motivation", "uncited_claim"),
        ("My background makes me a strong fit.", [], "motivation", "uncited_claim"),
        ("I deployed models on AWS.", ["role-9"], "claim", "unknown_fact"),
        # A number in a claim must be in the facts that sentence cites.
        ("I improved retention by 8%.", ["role-1-b1"], "claim", "unsupported_number"),
        ("Your team serves 40 countries.", [], "motivation", "unsupported_number"),
        # Placeholders.
        ("Reach me at [EMAIL].", [], "motivation", "contact_detail"),
        ("I worked at [COMPANY].", ["role-1"], "claim", "unknown_placeholder"),
        ("I built MLflow tracking for [NAME]'s team.", ["role-1-b2"], "claim", None),
    ],
)
def test_sentence_rules(facts: CandidateFacts, job: JobContext, text: str, ids: list[str], kind: str,
                        reason: str | None) -> None:
    context = ValidationContext(facts, job.jd_text, job.requirements, job.job_title, job.company_name)
    checked, got = check_text(text, ids, kind, context)
    assert got == reason, (text, got)
    assert (checked is None) == (reason is not None)


def test_placeholders_are_normalised_and_input_is_flagged(facts: CandidateFacts, job: JobContext) -> None:
    context = ValidationContext(facts, job.jd_text, job.requirements, job.job_title, job.company_name)
    checked, _ = check_text("I, [NAME], cut cost by [percentage].", ["role-1-b3"], "claim", context)
    assert checked is not None and checked.text == "I, [CANDIDATE_NAME], cut cost by [percentage]."
    assert checked.flags == ["needs_input"]


# --------------------------------------------------------------------------- generation with a fake model
def test_grounded_cover_letter_is_accepted(facts: CandidateFacts, job: JobContext) -> None:
    provider = FakeLLMProvider(GOOD_LETTER)
    draft = DraftGenerator(provider, sleep=lambda _s: None).generate("cover_letter", facts, job, GenerationOptions())
    assert draft.method == "ai" and draft.validation["rejected"] == 0
    sentences = [s for paragraph in draft.content["paragraphs"] for s in paragraph]
    assert len(sentences) == 5 and sentences[1]["fact_ids"] == ["role-1", "role-1-b1"]


def test_unsupported_sentences_are_dropped_not_shown(facts: CandidateFacts, job: JobContext) -> None:
    letter = {"paragraphs": [*GOOD_LETTER["paragraphs"], {"sentences": [FABRICATED[3]]}]}
    draft = DraftGenerator(FakeLLMProvider(letter), sleep=lambda _s: None).generate(
        "cover_letter", facts, job, GenerationOptions())
    text = render_text("cover_letter", draft.content, candidate_name=NAME, recipient_name=None)
    assert "40%" not in text and draft.validation["rejected"] == 1
    assert draft.validation["reasons"] == {"unsupported_number": 1}


def test_fabricated_answer_is_repaired(facts: CandidateFacts, job: JobContext) -> None:
    bad = {"paragraphs": [{"sentences": FABRICATED}]}
    provider = FakeLLMProvider(bad, GOOD_LETTER)
    draft = DraftGenerator(provider, sleep=lambda _s: None).generate("cover_letter", facts, job, GenerationOptions())
    assert len(provider.calls) == 2 and draft.validation["rejected"] == 0
    repair = provider.calls[1][-1]["content"]
    assert "unsupported" in repair and "Google" not in repair and "Stanford" not in repair


def test_persistent_fabrication_fails_as_ungrounded(facts: CandidateFacts, job: JobContext) -> None:
    bad = {"paragraphs": [{"sentences": FABRICATED}]}
    with pytest.raises(GenerationError) as error:
        DraftGenerator(FakeLLMProvider(bad, bad, bad), sleep=lambda _s: None).generate(
            "cover_letter", facts, job, GenerationOptions())
    assert error.value.code == "llm_ungrounded"


@pytest.mark.parametrize("kind", ["cover_letter", "outreach_linkedin", "outreach_email", "interview_prep"])
def test_prompt_contains_no_private_data(facts: CandidateFacts, job: JobContext, kind: str) -> None:
    provider = FakeLLMProvider(LLMTimeoutError("slow"), LLMTimeoutError("slow"), LLMTimeoutError("slow"))
    options = GenerationOptions(recipient_name="Jordan Avery", recipient_role="recruiter", focus_skills=["PyTorch"])
    try:
        DraftGenerator(provider, sleep=lambda _s: None).generate(kind, facts, job, options)
    except GenerationError:
        pass
    sent = provider.sent_text
    for private in (NAME, "Priya", "Raman", "priya.raman@example.com", "7700 900123", "linkedin.com/in",
                    "London, UK", "Jordan", "Avery"):
        assert private not in sent, (kind, private)
    assert "[role-1-b1]" in sent and "Machine Learning Engineer" in sent and '"recipient_role": "recruiter"' in sent


def test_without_a_model(facts: CandidateFacts, job: JobContext) -> None:
    generator = DraftGenerator(None)
    with pytest.raises(GenerationError) as error:
        generator.generate("cover_letter", facts, job, GenerationOptions())
    assert error.value.code == "llm_not_configured"
    draft = generator.generate("interview_prep", facts, job, GenerationOptions())
    assert draft.method == "rules" and draft.validation["ai_unavailable"] == "llm_not_configured"


def test_outreach_email_and_linkedin(facts: CandidateFacts, job: JobContext) -> None:
    email = {"subject": "Former Google engineer for your ML role", "sentences": [
        _s("I am writing about the Machine Learning Engineer role at Northwind AI.", kind="motivation"),
        _s("I built MLflow experiment tracking for 12 data scientists.", "role-1-b2"),
        _s("I deployed models on Kubernetes, reducing inference cost by 35%.", "role-1-b3"),
    ]}
    draft = DraftGenerator(FakeLLMProvider(email), sleep=lambda _s: None).generate(
        "outreach_email", facts, job, GenerationOptions())
    assert draft.content["subject"] == "Machine Learning Engineer application"  # invented employer replaced
    text = render_text("outreach_email", draft.content, candidate_name=NAME, recipient_name="Jordan Avery")
    assert text.startswith("Subject: Machine Learning Engineer application\n\nDear Jordan Avery,")
    assert text.endswith(f"Best regards,\n{NAME}")

    long_note = {"sentences": [
        _s("I am interested in the Machine Learning Engineer role at Northwind AI.", kind="motivation"),
        _s("I trained and deployed PyTorch computer vision models serving 3 million predictions per day.",
           "role-1-b1"),
        _s("I built MLflow experiment tracking and a model registry for 12 data scientists.", "role-1-b2"),
        _s("I deployed models on Kubernetes with Docker on AWS, reducing inference cost by 35%.", "role-1-b3"),
    ]}
    draft = DraftGenerator(FakeLLMProvider(long_note), sleep=lambda _s: None).generate(
        "outreach_linkedin", facts, job, GenerationOptions(), linkedin_budget=240)
    note = render_text("outreach_linkedin", draft.content, candidate_name=NAME, recipient_name="Jordan Avery")
    assert len(note) <= 300 and note.startswith("Hi Jordan,") and note.endswith(NAME)


def test_interview_prep_is_grounded(facts: CandidateFacts, job: JobContext) -> None:
    answer = {
        "questions": [
            {"question": "How have you deployed models with Kubernetes?", "category": "technical",
             "requirement": "Experience with Docker, Kubernetes and MLflow",
             "answer_points": [{"text": "Deployed models on Kubernetes with Docker on AWS, cutting cost by 35%.",
                                "fact_ids": ["role-1-b3"]},
                               {"text": "Ran Kubernetes clusters with 500 nodes.", "fact_ids": ["role-1"]}]},
            {"question": "How do you track experiments?", "category": "technical",
             "requirement": "A requirement the job never states",
             "answer_points": [{"text": "Built MLflow tracking for 12 data scientists.", "fact_ids": ["role-1-b2"]}]},
            {"question": "Tell us about your work on Kafka Streams at Uber.", "category": "technical",
             "requirement": None, "answer_points": []},
            {"question": "Tell me about a time you disagreed with a colleague.", "category": "behavioral",
             "requirement": None, "answer_points": []},
            {"question": "How do you present results to stakeholders?", "category": "behavioral",
             "requirement": None, "answer_points": [{"text": "Ran A/B tests and presented results to product teams.",
                                                     "fact_ids": ["role-2-b2"]}]},
        ],
        "gaps": [
            {"requirement": "Experience with TensorFlow or JAX", "question": "Have you used JAX?",
             "advice": "Say you have not used JAX yet and explain how your PyTorch work transfers."},
            {"requirement": "Experience with TensorFlow or JAX", "question": "Have you used JAX?",
             "advice": "Say you used JAX for 3 years."},
        ],
    }
    draft = DraftGenerator(FakeLLMProvider(answer), sleep=lambda _s: None).generate(
        "interview_prep", facts, job, GenerationOptions())
    questions = draft.content["questions"]
    assert [q["question"] for q in questions] == [
        "How have you deployed models with Kubernetes?", "How do you track experiments?",
        "Tell me about a time you disagreed with a colleague.", "How do you present results to stakeholders?"]
    assert [p["fact_ids"] for p in questions[0]["answer_points"]] == [["role-1-b3"]]  # 500 nodes dropped
    assert questions[1]["requirement"] is None  # not in the job description
    assert len(draft.content["gaps"]) == 1 and "3 years" not in str(draft.content["gaps"])


def test_interview_prep_falls_back_to_rules_when_the_model_fails(facts: CandidateFacts, job: JobContext) -> None:
    draft = DraftGenerator(FakeLLMProvider(*[LLMTimeoutError("slow")] * 3), sleep=lambda _s: None).generate(
        "interview_prep", facts, job, GenerationOptions())
    assert draft.method == "rules" and draft.validation["ai_unavailable"] == "llm_timeout"


def test_rule_based_interview_prep_quotes_facts_verbatim(facts: CandidateFacts, job: JobContext) -> None:
    content = rule_based_interview_prep(facts, job)
    texts = {fact.text for fact in facts.facts}
    points = [p for q in content["questions"] for p in q["answer_points"]]  # type: ignore[union-attr,index]
    assert points and all(p["text"] in texts for p in points)
    pytorch = next(q for q in content["questions"] if q["requirement"] == "PyTorch")  # type: ignore[union-attr,index]
    assert pytorch["answer_points"]
    gap_jd = JobContext.build("Engineer", None, ML_JD.replace("MLflow", "Kafka"))
    gaps = rule_based_interview_prep(facts, gap_jd)["gaps"]
    assert [gap["requirement"] for gap in gaps] == ["Apache Kafka"]  # type: ignore[index]


def test_render_fills_names_only_at_display_time() -> None:
    content = {"paragraphs": [[{"text": "I, [CANDIDATE_NAME], write to [RECIPIENT].", "fact_ids": [], "flags": []}]]}
    assert render_text("cover_letter", content, candidate_name=None, recipient_name=None) == (
        "Dear Hiring Manager,\n\nI, [Your name], write to the hiring team.\n\nSincerely,\n[Your name]")
    assert "Dear Jordan Avery," in render_text("cover_letter", content, candidate_name=NAME,
                                               recipient_name="Jordan Avery")
