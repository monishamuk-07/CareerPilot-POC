"""Identity redaction of resume text before it is sent to a language model (app.ats.redaction).

Unit tests for each rule, the cases that must stay unchanged, and an end-to-end check through the
real API and runner that only the sanitized text reaches the (fake) provider.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ats.redaction import redact_handles, redact_identity
from app.models.user import User
from app.tests.ats_factories import profile_data, store_resume
from app.tests.ats_scenarios import ML_JD, RESUMES
from app.tests.fakes import LLMSwitch
from app.tests.helpers import csrf_headers, register

ATS_URL = "/api/v1/ats"
NAME = "Priya Raman"


# --------------------------------------------------------------------------- name-derived handles
@pytest.mark.parametrize(
    "handle",
    [
        "priya.raman", "Priya.Raman", "PRIYA.RAMAN", "pRiYa.rAmAn",
        "priya_raman", "Priya_Raman", "PRIYA_RAMAN",
        "priya-raman", "priyaraman", "PriyaRaman", "PRIYARAMAN",
        "raman.priya", "raman_priya",
        "p.raman", "P_Raman", "priya.r", "priya_r",
        "priya.raman92", "priya_raman_2024", "priya97", "PRIYA_1997",
    ],
)
def test_name_derived_handles_are_redacted_in_any_case(handle: str) -> None:
    redacted = redact_identity(f"Find me as {handle} on most sites.", NAME)
    assert redacted == "Find me as [HANDLE] on most sites."


def test_handle_at_the_end_of_a_sentence_keeps_the_full_stop() -> None:
    assert redact_identity("My username is priya.raman.", NAME) == "My username is [HANDLE]."


# --------------------------------------------------------------------------- @handles
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tweets as @priyaraman about ML.", "Tweets as [HANDLE] about ML."),
        ("Follow @Priya.Raman or @PRIYA_RAMAN", "Follow [HANDLE] or [HANDLE]"),
        ("Runs @PriyaCodesML on YouTube", "Runs [HANDLE] on YouTube"),
        ("Community: @ml_builders_ldn (2k members)", "Community: [HANDLE] (2k members)"),
        ("Writes as @codewiz", "Writes as [HANDLE]"),
    ],
)
def test_at_handles_are_redacted(text: str, expected: str) -> None:
    assert redact_identity(text, NAME) == expected


def test_at_handles_are_redacted_without_a_known_name() -> None:
    assert redact_handles("Ping @someone_42 or @devguru", None) == "Ping [HANDLE] or [HANDLE]"


@pytest.mark.parametrize(
    "text",
    [
        "Java services with @Override, @Autowired and @Transactional",
        "Python decorators such as @property, @dataclass and @lru_cache",
        "Flask routes with @app.route and Celery @shared_task",
        "Angular packages @angular/core and @types/node",
        "Scaled ML @ 3 million requests per day",
    ],
)
def test_code_annotations_and_package_scopes_are_kept(text: str) -> None:
    assert redact_identity(text, NAME) == text


# --------------------------------------------------------------------------- labelled handles
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("GitHub: priyaraman", "GitHub: [HANDLE]"),
        ("Kaggle: pr_ml92 | LeetCode: codewiz", "Kaggle: [HANDLE] | LeetCode: [HANDLE]"),
        ("Twitter: @devguru", "Twitter: [HANDLE]"),
        ("username: p.raman", "username: [HANDLE]"),
    ],
)
def test_labelled_handles_are_redacted(text: str, expected: str) -> None:
    assert redact_identity(text, NAME) == expected


@pytest.mark.parametrize(
    "text",
    [
        "GitHub: led the migration of 40 repositories to Actions",
        "Kaggle: Grandmaster",
        "Medium: Expert",
    ],
)
def test_labels_followed_by_prose_or_titles_are_kept(text: str) -> None:
    assert redact_identity(text, NAME) == text


# --------------------------------------------------------------------------- ordinary content is unchanged
@pytest.mark.parametrize(
    "text",
    [
        "Built data_pipeline and feature_store services with node.js, scikit-learn and Vue.js 3.",
        "Used user_id and session_id keys; deployed my_project.v2 to k8s-prod-01.",
        "Projects: raman-spectra-classifier, priyanka_ui, Ramanujan solver.",
        "Applied raman spectroscopy to quality control.",
        "ASP.NET Core, C#, CI/CD, PostgreSQL 15, TensorFlow 2.15, gpt-4o, e.g. i.e.",
        "priya led the demo; the team will grow and rose to the challenge.",
    ],
)
def test_ordinary_words_and_technical_identifiers_are_unchanged(text: str) -> None:
    assert redact_identity(text, NAME) == text


def test_common_word_names_are_not_erased_from_prose() -> None:
    text = "Will Rose built it; sales will rise as the rose garden grows. Ping will.rose or will_rose."
    assert redact_identity(text, "Will Rose") == (
        "[NAME] built it; sales will rise as the rose garden grows. Ping [HANDLE] or [HANDLE]."
    )


def test_hyphenated_names_stay_names() -> None:
    assert redact_identity("Anne-Marie led it; ANNE-MARIE O'NEIL agreed.", "Anne-Marie O'Neil") == (
        "[NAME] led it; [NAME] agreed."
    )


def test_multiple_identity_patterns_in_one_resume() -> None:
    text = (
        "Priya Raman\n"
        "PROJECTS\n"
        "Open source as priya.raman, PRIYA_RAMAN on Docker Hub and @priyaraman on X.\n"
        "GitHub: p-raman92 | Kaggle: Grandmaster\n"
        "Priya's churn model with Python and scikit-learn; feature_store in node.js.\n"
    )
    assert redact_identity(text, NAME) == (
        "[NAME]\n"
        "PROJECTS\n"
        "Open source as [HANDLE], [HANDLE] on Docker Hub and [HANDLE] on X.\n"
        "GitHub: [HANDLE] | Kaggle: Grandmaster\n"
        "[NAME] churn model with Python and scikit-learn; feature_store in node.js.\n"
    )


# --------------------------------------------------------------------------- end to end: what the provider receives
IDENTITY_LINE = (
    "Find the code as priya.raman, Priya.Raman, PRIYA.RAMAN and priya_raman; "
    "tweets @priyaraman; email priya.raman@example.com; GitHub: priyaraman92\n"
)
LEAKS = ["priya.raman", "Priya.Raman", "PRIYA.RAMAN", "priya_raman", "@priyaraman", "priyaraman92",
         "priya.raman@example.com", "Priya", "PRIYA", "Raman", "RAMAN", "priya", "raman"]


@pytest.fixture
def account(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    client = make_client()
    assert register(client, email="handles@example.com").status_code == 201
    user = db.scalar(select(User).where(User.email == "handles@example.com"))
    assert user is not None
    return client, user


def test_only_sanitized_resume_text_reaches_the_provider(
    account: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch
) -> None:
    client, user = account
    text, answer = RESUMES["ml"]
    text = text.replace("PROJECTS\n", f"PROJECTS\n{IDENTITY_LINE}")
    assert all(leak in text for leak in LEAKS)  # the stored resume really contains them
    provider = ats_llm.install({"skills": [], "domain_terms": [], "responsibilities": []}, {"suggestions": []})
    resume = store_resume(db, user, text=text, extraction=profile_data(answer, full_name=NAME))
    response = client.post(f"{ATS_URL}/analyze", json={"resume_id": str(resume.id), "job_description": ML_JD},
                           headers=csrf_headers(client))
    assert response.status_code == 202, response.text
    assert client.get(f"{ATS_URL}/analyses/{response.json()['analysis']['id']}").json()["status"] == "succeeded"

    assert len(provider.calls) == 2
    sent = provider.sent_text
    for leak in LEAKS:
        assert leak not in sent, leak
    suggestions_prompt = "\n".join(message["content"] for message in provider.calls[1])
    assert ("Find the code as [HANDLE], [HANDLE], [HANDLE] and [HANDLE]; tweets [HANDLE]; "
            "email [EMAIL]; GitHub: [HANDLE]") in suggestions_prompt
    # Real resume content still reaches the model.
    assert "Trained and deployed PyTorch computer vision models" in suggestions_prompt
    assert "MLflow" in suggestions_prompt and "scikit-learn" in suggestions_prompt
