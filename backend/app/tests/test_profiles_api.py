"""API tests for the candidate profile: provenance, edits, resets, reprocessing, isolation."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CandidateProfile
from app.tests.fakes import FakeLLMProvider
from app.tests.helpers import DOCX_MIME, PROFILES, RESUMES, csrf_headers, register, upload
from app.tests.resume_factories import make_docx, make_text_pdf, valid_llm_answer

ME = f"{PROFILES}/me"


def _patch(client: TestClient, body: dict) -> object:  # type: ignore[type-arg]
    return client.patch(ME, json=body, headers=csrf_headers(client))


def _process_sample(client: TestClient, fake_llm: FakeLLMProvider, answer: dict | None = None) -> str:  # type: ignore[type-arg]
    fake_llm.queue(answer or valid_llm_answer())
    resume_id: str = upload(client, make_text_pdf()).json()["id"]
    return resume_id


def test_profile_before_any_resume_is_empty_and_marked_missing(client: TestClient) -> None:
    register(client)

    body = client.get(ME).json()

    assert body["has_profile"] is False
    assert body["source_resume"] is None
    assert body["personal"]["full_name"] == {"value": None, "source": "missing", "ai_value": None}
    assert body["work_experience"]["source"] == "missing"
    assert body["total_experience"] is None


def test_profile_after_processing_shows_ai_values(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    resume_id = _process_sample(client, fake_llm)

    body = client.get(ME).json()

    assert body["has_profile"] is True
    assert body["source_resume"]["id"] == resume_id
    assert body["personal"]["full_name"]["value"] == "Ada Lovelace"
    assert body["personal"]["full_name"]["source"] == "ai"
    assert body["personal"]["portfolio_url"]["source"] == "missing"
    assert body["skills"]["databases"]["value"] == ["PostgreSQL", "Redis"]
    assert len(body["work_experience"]["value"]) == 2
    assert body["total_experience"]["months"] >= 31  # computed from month-level dates
    assert body["review_required"] is False


def test_user_edits_are_marked_as_user_and_keep_the_ai_value(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    _process_sample(client, fake_llm)

    response = _patch(
        client,
        {
            "personal": {"full_name": "Augusta Ada King", "portfolio_url": "ada.dev"},
            "skills": {"frameworks": ["FastAPI", "Flask"]},
            "work_experience": [
                {"company": "Analytical Engines Ltd", "job_title": "Principal Engineer", "start_date": "Jan 2021", "end_date": "present"}
            ],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["personal"]["full_name"] == {
        "value": "Augusta Ada King",
        "source": "user",
        "ai_value": "Ada Lovelace",
    }
    assert body["personal"]["portfolio_url"]["value"] == "https://ada.dev"
    assert body["personal"]["email"]["source"] == "ai"  # untouched fields stay AI
    assert body["skills"]["frameworks"]["value"] == ["FastAPI", "Flask"]
    job = body["work_experience"]["value"][0]
    assert (job["start_date"], job["is_current"]) == ("2021-01", True)
    assert body["work_experience"]["source"] == "user"
    assert len(body["work_experience"]["ai_value"]) == 2


def test_confirming_an_empty_value_is_recorded_as_user_choice(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    _process_sample(client, fake_llm)

    body = _patch(client, {"personal": {"phone": None}, "certifications": []}).json()  # type: ignore[attr-defined]

    assert body["personal"]["phone"] == {"value": None, "source": "user", "ai_value": "+44 20 7946 0958"}
    assert body["certifications"]["value"] == [] and body["certifications"]["source"] == "user"


def test_reset_restores_the_ai_value(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    _process_sample(client, fake_llm)
    _patch(client, {"personal": {"full_name": "Someone Else"}})

    body = _patch(client, {"reset": ["personal.full_name"]}).json()  # type: ignore[attr-defined]

    assert body["personal"]["full_name"]["value"] == "Ada Lovelace"
    assert body["personal"]["full_name"]["source"] == "ai"


def test_user_edits_survive_processing_a_newer_resume(
    client: TestClient, db: Session, fake_llm: FakeLLMProvider
) -> None:
    register(client)
    _process_sample(client, fake_llm)
    _patch(client, {"personal": {"full_name": "Augusta Ada King"}, "achievements": ["Gold medal"]})

    newer = valid_llm_answer()
    newer["skills"]["frameworks"] = ["FastAPI"]
    newer["achievements"] = []
    newer["work_experience"] = newer["work_experience"][:1]
    newer["projects"] = []
    newer["certifications"] = []
    newer["education"][0]["grade"] = None
    newer["skills"]["ai_ml"] = []
    newer["skills"]["cloud_devops"] = []
    fake_llm.queue(newer)
    second_id = upload(client, make_docx(), "newer.docx", DOCX_MIME).json()["id"]

    body = client.get(ME).json()
    assert body["source_resume"]["id"] == second_id  # AI values now come from the newer resume
    assert body["personal"]["full_name"]["value"] == "Augusta Ada King"  # correction kept
    assert body["personal"]["full_name"]["source"] == "user"
    assert body["achievements"]["value"] == ["Gold medal"]
    assert body["skills"]["frameworks"]["value"] == ["FastAPI"]  # un-edited field follows new AI data
    assert db.scalar(select(func.count()).select_from(CandidateProfile)) == 1  # no duplicate profile


def test_deleting_the_source_resume_falls_back_to_the_previous_one(
    client: TestClient, fake_llm: FakeLLMProvider
) -> None:
    register(client)
    first = _process_sample(client, fake_llm)
    second = _process_sample(client, fake_llm)
    assert client.get(ME).json()["source_resume"]["id"] == second

    client.delete(f"{RESUMES}/{second}", headers=csrf_headers(client))

    assert client.get(ME).json()["source_resume"]["id"] == first


def test_profile_can_be_edited_before_any_resume_exists(client: TestClient) -> None:
    register(client)

    body = _patch(client, {"summary": {"headline": "Data engineer"}}).json()  # type: ignore[attr-defined]

    assert body["has_profile"] is True
    assert body["summary"]["headline"] == {"value": "Data engineer", "source": "user", "ai_value": None}


def test_invalid_profile_updates_are_rejected(client: TestClient) -> None:
    register(client)
    bad_bodies = [
        {},  # nothing to change
        {"user_id": "00000000-0000-0000-0000-000000000000", "summary": {"headline": "x"}},
        {"personal": {"email": "not-an-email"}},
        {"personal": {"linkedin_url": "https://evil.example.com/in/ada"}},
        {"personal": {"github_url": "javascript:alert(1)"}},
        {"personal": {"phone": "call me maybe"}},
        {"personal": {"is_admin": True}},
        {"work_experience": [{"company": "X", "salary": 1}]},
        {"skills": {"frameworks": "React"}, "reset": ["skills.frameworks"]},
        {"reset": ["personal.password"]},
        {"summary": {"summary": "x" * 5000}},
    ]
    for body in bad_bodies:
        response = _patch(client, body)
        assert response.status_code == 422, body  # type: ignore[attr-defined]


def test_profile_update_requires_authentication_and_csrf(client: TestClient) -> None:
    assert client.get(ME).status_code == 401
    assert client.patch(ME, json={"summary": {"headline": "x"}}).status_code == 401
    register(client)
    assert client.patch(ME, json={"summary": {"headline": "x"}}).status_code == 403


def test_profiles_are_isolated_between_users(make_client, fake_llm: FakeLLMProvider) -> None:  # type: ignore[no-untyped-def]
    alice, bob = make_client(), make_client()
    register(alice, email="alice@example.com")
    register(bob, email="bob@example.com")
    _process_sample(alice, fake_llm)

    bob_view = bob.get(ME).json()
    assert bob_view["has_profile"] is False
    assert bob_view["personal"]["full_name"]["value"] is None

    _patch(bob, {"personal": {"full_name": "Bob Builder"}})
    assert alice.get(ME).json()["personal"]["full_name"]["value"] == "Ada Lovelace"
    assert bob.get(ME).json()["personal"]["full_name"]["value"] == "Bob Builder"
