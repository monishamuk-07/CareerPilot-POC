"""AI steps of the ATS analyzer through the real API and runner, with a controlled fake LLM.

Checks what is sent to the model (no contact details, no name) and that model output is
grounded: invented requirements, metrics, skills and experience are rejected or flagged, and
any model failure leaves a complete rule-based analysis.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ats.redaction import replace_name
from app.llm.base import LLMProviderError, LLMTimeoutError
from app.models.user import User
from app.tests.ats_factories import profile_data, store_resume
from app.tests.ats_scenarios import DATA_JD, ML_JD, RESUMES
from app.tests.fakes import FakeLLMProvider, LLMSwitch
from app.tests.helpers import csrf_headers, register

ATS = "/api/v1/ats"
ML_TEXT, ML_ANSWER = RESUMES["ml"]
# Contact details and the name appear in the header and, deliberately, inside the body as well.
ML_TEXT_WITH_BODY_CONTACTS = ML_TEXT.replace(
    "PROJECTS\n",
    "PROJECTS\nPortfolio: https://github.com/priyaraman and linkedin.com/in/priya-raman-ml "
    "(email priya.raman@example.com, phone +44 7700 900123). Priya ran the demo day.\n",
)
PRIVATE = ["priya.raman@example.com", "7700 900123", "+44", "github.com/priyaraman", "linkedin.com/in/priya-raman",
           "Priya", "PRIYA", "Raman"]

NO_ENRICHMENT = {"skills": [], "domain_terms": [], "responsibilities": []}


@pytest.fixture
def account(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    client = make_client()
    assert register(client, email="priya@example.com").status_code == 201
    user = db.scalar(select(User).where(User.email == "priya@example.com"))
    assert user is not None
    return client, user


def _run(client: TestClient, db: Session, user: User, jd: str = ML_JD, text: str = ML_TEXT) -> dict[str, Any]:
    resume = store_resume(db, user, text=text, extraction=profile_data(ML_ANSWER, full_name="Priya Raman"))
    response = client.post(f"{ATS}/analyze", json={"resume_id": str(resume.id), "job_description": jd},
                           headers=csrf_headers(client))
    assert response.status_code == 202, response.text
    detail = client.get(f"{ATS}/analyses/{response.json()['analysis']['id']}").json()
    assert detail["status"] == "succeeded"
    return dict(detail)


def _suggestion(**values: Any) -> dict[str, Any]:
    return {"category": "experience", "current_content": None, "issue": "Issue", "suggestion": "Suggestion",
            "reason": "Reason", "related_requirement": None, "requires_user_verification": False} | values


# --------------------------------------------------------------------------- privacy
def test_no_contact_details_or_name_reach_the_model(account: tuple[TestClient, User], db: Session,
                                                    ats_llm: LLMSwitch) -> None:
    client, user = account
    provider = ats_llm.install(NO_ENRICHMENT, {"suggestions": []})
    _run(client, db, user, text=ML_TEXT_WITH_BODY_CONTACTS)
    assert len(provider.calls) == 2  # enrichment and suggestions
    enrichment_text = "\n".join(message["content"] for message in provider.calls[0])
    suggestion_text = "\n".join(message["content"] for message in provider.calls[1])
    assert "Machine Learning Engineer" in enrichment_text and "PyTorch" in suggestion_text  # real content is sent
    for private in PRIVATE:
        assert private not in provider.sent_text, private
    assert "[NAME] ran the demo day" in suggestion_text
    assert "Trained and deployed PyTorch computer vision models" in suggestion_text


def test_job_description_enrichment_receives_only_the_job_description(
    account: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch
) -> None:
    client, user = account
    provider = ats_llm.install(NO_ENRICHMENT, {"suggestions": []})
    _run(client, db, user)
    enrichment_text = "\n".join(message["content"] for message in provider.calls[0])
    assert "Visionary AI" not in enrichment_text and "MLflow experiment tracking" not in enrichment_text


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("Priya Raman", "PRIYA RAMAN led it", "[NAME] led it"),
        ("Priya Raman", "Priya's model; RAMAN, P.", "[NAME] model; [NAME], P."),
        ("Will Rose", "Will Rose will grow roses", "[NAME] will grow roses"),
        ("Anne-Marie O'Neil", "ANNE-MARIE O'NEIL and Anne-Marie", "[NAME] and [NAME]"),
        (None, "Priya", "Priya"),
    ],
)
def test_name_replacement(name: str | None, text: str, expected: str) -> None:
    assert replace_name(text, name) == expected


# --------------------------------------------------------------------------- grounding
def test_job_description_terms_must_be_quoted_from_the_description(
    account: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch
) -> None:
    client, user = account
    ats_llm.install(
        {
            "skills": [
                {"term": "MLflow", "importance": "required", "evidence": "Experience with Docker, Kubernetes and MLflow"},
                # Not in the description at all.
                {"term": "Ray", "importance": "required", "evidence": "Experience with Ray clusters"},
                # Real-looking evidence, but the term is not in it.
                {"term": "Triton", "importance": "required", "evidence": "Strong Python and PyTorch skills"},
            ],
            "domain_terms": [
                {"term": "SageMaker", "importance": "required", "evidence": "Familiarity with AWS SageMaker"},
                {"term": "HIPAA", "importance": "required", "evidence": "Knowledge of HIPAA"},
            ],
            "responsibilities": ["Lead a team of 40 researchers"],
        },
        {"suggestions": []},
    )
    detail = _run(client, db, user)
    requirements = detail["requirements"]
    every = json.dumps(requirements)
    for invented in ("Ray", "Triton", "HIPAA", "40 researchers"):
        assert invented not in every, invented
    # SageMaker is in a "Nice to have" line: the model's "required" is overridden by the section.
    assert {"term": "SageMaker", "importance": "preferred"}.items() <= next(
        term for term in requirements["domain_terms"] if term["term"] == "SageMaker").items()
    assert detail["ai"]["jd_enrichment"]["rejected"] >= 4


def test_suggestions_cannot_invent_metrics_experience_or_skills(
    account: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch
) -> None:
    client, user = account
    ats_llm.install(NO_ENRICHMENT, {"suggestions": [
        # Grounded: quotes the resume and keeps its numbers.
        _suggestion(current_content="Built MLflow experiment tracking and model registry for 12 data scientists.",
                    suggestion="Say what the registry enabled for the 12 data scientists, such as faster releases.",
                    related_requirement="Build MLOps tooling for experiment tracking and model monitoring"),
        # Invented metric.
        _suggestion(current_content="Ran A/B tests and presented results to product teams.",
                    suggestion="Say the A/B tests lifted conversion by 27%."),
        # Misquoted resume content (invented experience).
        _suggestion(current_content="Led a team of 15 engineers at Google.", suggestion="Lead with this."),
        # Adds a skill the resume does not show, claiming no verification is needed.
        _suggestion(category="skills", suggestion="Add JAX to your skills section.",
                    related_requirement="Experience with TensorFlow or JAX"),
        # Requirement that is not in the job description.
        _suggestion(category="keywords", suggestion="Mention Rust.", related_requirement="Strong Rust skills"),
    ]})
    detail = _run(client, db, user)
    ai_recs = [rec for rec in detail["recommendations"] if rec["origin"] == "ai"]
    text = json.dumps(ai_recs)
    assert "27%" not in text and "Google" not in text
    by_suggestion = {rec["suggestion"]: rec for rec in ai_recs}
    assert "Say what the registry enabled for the 12 data scientists, such as faster releases." in by_suggestion
    jax = by_suggestion["Add JAX to your skills section."]
    assert jax["requires_verification"] is True
    rust = by_suggestion.get("Mention Rust.")
    assert rust is None or rust["related_requirement"] is None
    assert detail["ai"]["suggestions"]["rejected"] >= 2


# --------------------------------------------------------------------------- failures
@pytest.mark.parametrize(
    "answers",
    [
        ["not json at all"] * 6,
        [{"skills": "MLflow"}] * 3 + [{"suggestions": [{"category": "made-up"}]}] * 3,
        [LLMTimeoutError("slow")] * 6,
        [LLMProviderError("down", status_code=503)] * 6,
    ],
    ids=["unparseable", "schema-invalid", "timeout", "unavailable"],
)
def test_model_failures_fall_back_to_the_rule_based_analysis(
    account: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch, answers: list[Any]
) -> None:
    client, user = account
    ats_llm.install(*answers)
    detail = _run(client, db, user, jd=DATA_JD)
    assert detail["ai"]["status"] == "failed"
    assert detail["ai"]["jd_enrichment"]["status"] == "failed"
    assert detail["ai"]["suggestions"]["status"] == "failed"
    assert detail["recommendations"] and {rec["origin"] for rec in detail["recommendations"]} == {"rule"}

    # The score is the same as with no model at all: AI never changes it.
    ats_llm.provider = None
    without_ai = _run(client, db, user, jd=DATA_JD)
    assert without_ai["ai"]["status"] == "disabled"
    assert without_ai["overall_score"] == detail["overall_score"]


def test_one_failed_step_is_partial(account: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch) -> None:
    client, user = account
    provider: FakeLLMProvider = ats_llm.install(NO_ENRICHMENT, *([LLMTimeoutError("slow")] * 3))
    detail = _run(client, db, user)
    assert detail["ai"]["status"] == "partial"
    assert detail["ai"]["jd_enrichment"]["status"] == "succeeded"
    assert detail["ai"]["suggestions"] | {"accepted": 0} == {"status": "failed", "code": "llm_timeout",
                                                             "accepted": 0, "rejected": 0}
    assert len(provider.calls) == 4
