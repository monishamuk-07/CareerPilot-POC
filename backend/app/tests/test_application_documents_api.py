"""Application drafts API (Phase 7): generation, retry, staleness, versioning, editing, export.

Generation runs inline against a fake LLM. Covers the grounding guarantee end to end (fabricated drafts are
discarded, never shown), privacy (the model never receives names, contact details, the recipient or notes),
ownership, CSRF, validation, limits, the Celery dispatch path and logging.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm.base import LLMTimeoutError
from app.models.application import ApplicationDocument
from app.models.user import User
from app.services.copilot_runner import CopilotRunner
from app.services.copilot_runtime import CopilotRuntime
from app.services.profile_service import ProfileService
from app.tests.ats_factories import profile_data, store_resume
from app.tests.ats_scenarios import ML_JD, RESUMES
from app.tests.fakes import LLMSwitch
from app.tests.helpers import csrf_headers, register
from app.tests.match_factories import seed_job
from app.tests.test_copilot_generation import FABRICATED, GOOD_LETTER

APPS = "/api/v1/applications"
ML_TEXT, ML_ANSWER = RESUMES["ml"]
NAME = "Priya Raman"
PRIVATE = (NAME, "Priya", "Raman", "priya.raman@example.com", "7700 900123", "linkedin.com/in", "Jordan", "Avery",
           "Sam Okafor", "London, UK")


def _account(make_client: Callable[[], TestClient], db: Session, email: str, *, profile: bool = True
             ) -> tuple[TestClient, User]:
    client = make_client()
    assert register(client, email=email, full_name=NAME).status_code == 201
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    if profile:
        resume = store_resume(db, user, text=ML_TEXT, extraction=profile_data(ML_ANSWER, full_name=NAME))
        ProfileService(db).attach_extraction(resume)
        db.commit()
        personal = {"full_name": NAME, "email": "priya.raman@example.com", "phone": "+44 7700 900123",
                    "location": "London, UK", "linkedin_url": "https://www.linkedin.com/in/priya-raman"}
        response = client.patch("/api/v1/profiles/me", json={"personal": personal}, headers=csrf_headers(client))
        assert response.status_code == 200, response.text
    return client, user


@pytest.fixture
def ada(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    return _account(make_client, db, "ada@example.com")


@pytest.fixture
def bob(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    return _account(make_client, db, "bob@example.com")


def _application(client: TestClient, **values: Any) -> str:
    body = {"job_description": ML_JD, "job_title": "Machine Learning Engineer", "company_name": "Northwind AI",
            "notes": "Referred by Sam Okafor."} | values
    response = client.post(APPS, json=body, headers=csrf_headers(client))
    assert response.status_code == 201, response.text
    return str(response.json()["application"]["id"])


def _docs(app_id: str) -> str:
    return f"{APPS}/{app_id}/documents"


def _request(client: TestClient, app_id: str, kind: str = "cover_letter", expected: int = 202,
             **options: Any) -> dict[str, Any]:
    response = client.post(_docs(app_id), json={"kind": kind, "options": options}, headers=csrf_headers(client))
    assert response.status_code == expected, response.text
    return dict(response.json())


def _read(client: TestClient, app_id: str, doc_id: str) -> dict[str, Any]:
    response = client.get(f"{_docs(app_id)}/{doc_id}")
    assert response.status_code == 200, response.text
    return dict(response.json())


def _generate(client: TestClient, app_id: str, kind: str = "cover_letter", **options: Any) -> dict[str, Any]:
    accepted = _request(client, app_id, kind, **options)
    return _read(client, app_id, accepted["document"]["id"])


def _row(db: Session, user: User, app_id: str, *, kind: str = "cover_letter", version: int = 1,
         status: str = "queued", started_at: datetime | None = None) -> ApplicationDocument:
    document = ApplicationDocument(
        application_id=uuid.UUID(app_id), user_id=user.id, kind=kind, version=version, status=status, options={},
        started_at=started_at, facts_fingerprint="f" * 64, jd_fingerprint="j" * 64,
    )
    db.add(document)
    db.commit()
    return document


# --------------------------------------------------------------------------- generation
def test_grounded_cover_letter_end_to_end(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    provider = copilot_llm.install(GOOD_LETTER)
    app_id = _application(client)
    accepted = _request(client, app_id, recipient_name="Jordan Avery", recipient_role="hiring_manager",
                        focus_skills=["pytorch"])
    assert accepted["created"] is True and accepted["mode"] == "inline"
    assert accepted["document"]["status"] == "queued" and accepted["document"]["version"] == 1
    assert accepted["document"]["options"]["focus_skills"] == ["PyTorch"]  # canonical name

    document = _read(client, app_id, accepted["document"]["id"])
    assert document["status"] == "succeeded" and document["method"] == "ai" and document["attempts"] == 1
    assert document["text"].startswith("Dear Jordan Avery,") and document["text"].endswith(NAME)
    assert "3 million predictions per day" in document["text"]
    assert document["facts"]["role-1-b2"].startswith("Built MLflow") or "MLflow" in document["facts"]["role-1-b2"]
    assert document["validation"]["rejected"] == 0 and document["is_stale"] is False
    assert document["source_resume"] and document["llm_model"] == "fake-model"

    sent = provider.sent_text
    for private in PRIVATE:
        assert private not in sent, private
    assert "Machine Learning Engineer" in sent and "[role-1-b1]" in sent


def test_fabricated_drafts_fail_and_are_never_shown(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    bad = {"paragraphs": [{"sentences": FABRICATED}]}
    copilot_llm.install(bad, bad, bad)
    app_id = _application(client)
    document = _generate(client, app_id)
    assert document["status"] == "failed" and document["error_code"] == "llm_ungrounded"
    assert document["text"] is None and document["content"] is None and document["can_retry"] is True
    assert "Google" not in str(document) and "Stanford" not in str(document)

    copilot_llm.install(GOOD_LETTER)
    response = client.post(f"{_docs(app_id)}/{document['id']}/retry", headers=csrf_headers(client))
    assert response.status_code == 202, response.text
    retried = _read(client, app_id, document["id"])
    assert retried["status"] == "succeeded" and retried["error_code"] is None and retried["attempts"] == 2
    assert retried["version"] == 1


def test_without_ai_only_interview_prep_is_written(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    app_id = _application(client)
    letter = _generate(client, app_id)
    assert letter["status"] == "failed" and letter["error_code"] == "llm_not_configured"
    assert letter["error_message"] == "AI drafting is not configured on this server."
    prep = _generate(client, app_id, "interview_prep")
    assert prep["status"] == "succeeded" and prep["method"] == "rules" and prep["llm_model"] is None
    assert prep["content"]["questions"] and prep["text"]
    for private in PRIVATE:
        assert private not in prep["text"], private


def test_outreach_messages(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    app_id = _application(client)
    sentences = [
        {"text": "I am interested in the Machine Learning Engineer role at Northwind AI.", "fact_ids": [],
         "kind": "motivation"},
        {"text": "I built MLflow experiment tracking and a model registry for 12 data scientists.",
         "fact_ids": ["role-1-b2"], "kind": "claim"},
        {"text": "I deployed models on Kubernetes with Docker on AWS, reducing inference cost by 35%.",
         "fact_ids": ["role-1-b3"], "kind": "claim"},
    ]
    copilot_llm.install({"subject": "ML Engineer role", "sentences": sentences}, {"subject": None, "sentences": sentences})
    email = _generate(client, app_id, "outreach_email", recipient_name="Jordan Avery")
    assert email["status"] == "succeeded" and email["text"].startswith("Subject: ")
    assert "Dear Jordan Avery," in email["text"] and email["text"].endswith(NAME)
    note = _generate(client, app_id, "outreach_linkedin", recipient_name="Jordan Avery")
    assert note["status"] == "succeeded" and len(note["text"]) <= 300 and note["text"].startswith("Hi Jordan,")


def test_runner_requeues_retryable_errors_until_the_last_attempt(
    ada: tuple[TestClient, User], db: Session, copilot_llm: LLMSwitch, copilot_runtime: CopilotRuntime,
) -> None:
    client, user = ada
    app_id = _application(client)
    document = _row(db, user, app_id)
    copilot_llm.install(*[LLMTimeoutError("slow")] * 6)
    outcome = CopilotRunner(copilot_runtime).process(document.id, final_attempt=False)
    assert outcome.status == "requeued" and outcome.error_code == "llm_timeout"
    db.refresh(document)
    assert document.status == "queued" and document.attempts == 1 and document.finished_at is None
    outcome = CopilotRunner(copilot_runtime).process(document.id, final_attempt=True)
    assert outcome.status == "failed"
    db.refresh(document)
    assert document.status == "failed" and document.attempts == 2 and document.error_code == "llm_timeout"
    # A duplicate delivery finds nothing to claim.
    assert CopilotRunner(copilot_runtime).process(document.id).status == "skipped"


# --------------------------------------------------------------------------- versions and limits
def test_versions_are_numbered_and_pruned(ada: tuple[TestClient, User], copilot_llm: LLMSwitch,
                                          copilot_runtime: CopilotRuntime) -> None:
    client, _ = ada
    copilot_runtime.settings = get_settings().model_copy(update={"copilot_max_versions_per_kind": 2})
    copilot_llm.install(GOOD_LETTER, GOOD_LETTER, GOOD_LETTER)
    app_id = _application(client)
    versions = [_generate(client, app_id)["version"] for _ in range(3)]
    assert versions == [1, 2, 3]
    items = client.get(_docs(app_id), params={"kind": "cover_letter"}).json()["items"]
    assert [item["version"] for item in items] == [3, 2]
    assert client.get(_docs(app_id), params={"kind": "memo"}).status_code == 422


def test_a_draft_being_written_is_reused(ada: tuple[TestClient, User], db: Session) -> None:
    client, user = ada
    app_id = _application(client)
    existing = _row(db, user, app_id)
    accepted = _request(client, app_id)
    assert accepted["created"] is False and accepted["document"]["id"] == str(existing.id)
    assert len(client.get(_docs(app_id)).json()["items"]) == 1


def test_active_drafts_per_user_are_capped(ada: tuple[TestClient, User], db: Session,
                                           copilot_runtime: CopilotRuntime) -> None:
    client, user = ada
    copilot_runtime.settings = get_settings().model_copy(update={"copilot_max_active_per_user": 1})
    app_id = _application(client)
    _row(db, user, app_id)
    response = client.post(_docs(app_id), json={"kind": "interview_prep"}, headers=csrf_headers(client))
    assert response.status_code == 429 and response.headers["Retry-After"] == "30"


def test_generation_requests_are_rate_limited(ada: tuple[TestClient, User], db: Session) -> None:
    client, user = ada
    app_id = _application(client)
    _row(db, user, app_id)  # every request reuses it, so nothing is generated
    for _ in range(30):
        _request(client, app_id)
    assert client.post(_docs(app_id), json={"kind": "cover_letter"}, headers=csrf_headers(client)).status_code == 429


# --------------------------------------------------------------------------- celery dispatch
def test_celery_dispatch_sends_only_the_id(ada: tuple[TestClient, User], copilot_runtime: CopilotRuntime,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workers import tasks

    client, _ = ada
    copilot_runtime.settings = get_settings().model_copy(update={"copilot_processing_mode": "celery"})
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(tasks.generate_application_document_task, "apply_async",
                        lambda **kwargs: sent.append(kwargs))
    app_id = _application(client)
    accepted = _request(client, app_id)
    assert accepted["mode"] == "celery" and accepted["document"]["status"] == "queued"
    assert sent == [{"kwargs": {"document_id": accepted["document"]["id"]}, "retry": False}]


def test_queue_unavailable(ada: tuple[TestClient, User], copilot_runtime: CopilotRuntime,
                           monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workers import tasks

    client, _ = ada
    copilot_runtime.settings = get_settings().model_copy(update={"copilot_processing_mode": "celery"})

    def broken(**_kwargs: Any) -> None:
        raise ConnectionError("redis://secret-host:6379 refused")

    monkeypatch.setattr(tasks.generate_application_document_task, "apply_async", broken)
    app_id = _application(client)
    response = client.post(_docs(app_id), json={"kind": "cover_letter"}, headers=csrf_headers(client))
    assert response.status_code == 503 and "secret-host" not in response.text
    [item] = client.get(_docs(app_id)).json()["items"]
    assert item["status"] == "failed" and item["error_code"] == "queue_unavailable" and item["can_retry"] is True


# --------------------------------------------------------------------------- staleness
def test_drafts_report_profile_and_job_changes(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    copilot_llm.install(GOOD_LETTER)
    app_id = _application(client)
    document = _generate(client, app_id)
    assert document["is_stale"] is False

    response = client.patch(f"{APPS}/{app_id}", json={"job_description": ML_JD + "\n- Experience with ONNX"},
                            headers=csrf_headers(client))
    assert response.status_code == 200, response.text
    assert _read(client, app_id, document["id"])["stale_reasons"] == ["job_changed"]

    response = client.patch("/api/v1/profiles/me", json={"achievements": ["Won an internal hackathon."]},
                            headers=csrf_headers(client))
    assert response.status_code == 200, response.text
    assert _read(client, app_id, document["id"])["stale_reasons"] == ["profile_changed", "job_changed"]


def test_a_removed_job_is_reported_and_blocks_new_drafts(ada: tuple[TestClient, User], db: Session,
                                                         copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    job = seed_job(db, 1, title="Machine Learning Engineer", company_name="Northwind AI", description_html=ML_JD)
    response = client.post(APPS, json={"job_id": str(job.id)}, headers=csrf_headers(client))
    assert response.status_code == 201, response.text
    app_id = response.json()["application"]["id"]
    copilot_llm.install(GOOD_LETTER)
    document = _generate(client, app_id)
    assert document["status"] == "succeeded" and document["is_stale"] is False

    db.delete(job)
    db.commit()
    assert _read(client, app_id, document["id"])["stale_reasons"] == ["job_removed"]
    response = client.post(_docs(app_id), json={"kind": "cover_letter"}, headers=csrf_headers(client))
    assert response.status_code == 409 and "removed" in response.json()["detail"]


def test_an_empty_profile_cannot_be_written_from(make_client: Callable[[], TestClient], db: Session) -> None:
    client, _ = _account(make_client, db, "new@example.com", profile=False)
    app_id = _application(client)
    response = client.post(_docs(app_id), json={"kind": "interview_prep"}, headers=csrf_headers(client))
    assert response.status_code == 409 and "profile" in response.json()["detail"]


# --------------------------------------------------------------------------- edit, delete, export
def test_edit_reset_and_export(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    copilot_llm.install(GOOD_LETTER)
    app_id = _application(client)
    document = _generate(client, app_id)
    url = f"{_docs(app_id)}/{document['id']}"

    edited = client.patch(url, json={"edited_text": "My own letter.\n\nThanks & regards <b>Priya</b>"},
                          headers=csrf_headers(client))
    assert edited.status_code == 200 and edited.json()["is_edited"] is True
    assert edited.json()["text"].startswith("My own letter.") and edited.json()["generated_text"] == document["text"]

    txt = client.get(f"{url}/export", params={"format": "txt"})
    assert txt.status_code == 200 and txt.text.startswith("My own letter.")
    assert txt.headers["content-disposition"].startswith('attachment; filename="cover-letter-v1-')
    assert txt.headers["x-content-type-options"] == "nosniff" and "no-store" in txt.headers["cache-control"]
    docx = client.get(f"{url}/export", params={"format": "docx"})
    assert docx.status_code == 200 and docx.content[:2] == b"PK"
    pdf = client.get(f"{url}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    with pymupdf.open(stream=pdf.content, filetype="pdf") as rendered:
        assert "Thanks & regards <b>Priya</b>" in "".join(page.get_text() for page in rendered)  # escaped, not markup
    assert client.get(f"{url}/export", params={"format": "exe"}).status_code == 422

    reset = client.patch(url, json={"edited_text": None}, headers=csrf_headers(client))
    assert reset.status_code == 200 and reset.json()["is_edited"] is False and reset.json()["text"] == document["text"]
    assert client.patch(url, json={"edited_text": "x" * 20_001}, headers=csrf_headers(client)).status_code == 422


def test_failed_drafts_cannot_be_edited_or_exported(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    app_id = _application(client)
    document = _generate(client, app_id)  # no AI: failed
    url = f"{_docs(app_id)}/{document['id']}"
    assert client.patch(url, json={"edited_text": "Mine"}, headers=csrf_headers(client)).status_code == 409
    assert client.get(f"{url}/export").status_code == 409


def test_delete_and_retry_respect_running_and_stalled_drafts(ada: tuple[TestClient, User], db: Session) -> None:
    client, user = ada
    app_id = _application(client)
    running = _row(db, user, app_id, status="running", started_at=datetime.now(UTC))
    url = f"{_docs(app_id)}/{running.id}"
    assert client.delete(url, headers=csrf_headers(client)).status_code == 409
    assert client.post(f"{url}/retry", headers=csrf_headers(client)).status_code == 409

    stalled = _row(db, user, app_id, kind="interview_prep", status="running",
                   started_at=datetime.now(UTC) - timedelta(hours=3))
    summary = _read(client, app_id, str(stalled.id))
    assert summary["is_stalled"] is True and summary["can_retry"] is True
    assert client.delete(f"{_docs(app_id)}/{stalled.id}", headers=csrf_headers(client)).status_code == 204
    assert client.get(f"{_docs(app_id)}/{stalled.id}").status_code == 404


def test_succeeded_drafts_cannot_be_retried(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    copilot_llm.install(GOOD_LETTER)
    app_id = _application(client)
    document = _generate(client, app_id)
    response = client.post(f"{_docs(app_id)}/{document['id']}/retry", headers=csrf_headers(client))
    assert response.status_code == 409


# --------------------------------------------------------------------------- validation, ownership, CSRF
@pytest.mark.parametrize(
    "body",
    [
        {"kind": "memo"},
        {"kind": "cover_letter", "options": {"tone": "sarcastic"}},
        {"kind": "cover_letter", "options": {"candidate_name": "Someone"}},
        {"kind": "cover_letter", "options": {"focus_skills": ["COBOL"]}},
        {"kind": "cover_letter", "options": {"focus_skills": ["a", "b", "c", "d", "e", "f"]}},
        {"kind": "cover_letter", "user_id": str(uuid.uuid4())},
    ],
)
def test_invalid_requests(ada: tuple[TestClient, User], body: dict[str, Any]) -> None:
    client, _ = ada
    app_id = _application(client)
    assert client.post(_docs(app_id), json=body, headers=csrf_headers(client)).status_code == 422


def test_drafts_belong_to_their_owner(ada: tuple[TestClient, User], bob: tuple[TestClient, User],
                                      copilot_llm: LLMSwitch) -> None:
    ada_client, _ = ada
    bob_client, _ = bob
    copilot_llm.install(GOOD_LETTER)
    ada_app = _application(ada_client)
    document = _generate(ada_client, ada_app)
    bob_app = _application(bob_client)
    for app_id in (ada_app, bob_app):
        url = f"{_docs(app_id)}/{document['id']}"
        assert bob_client.get(url).status_code == 404
        assert bob_client.get(f"{url}/export").status_code == 404
        assert bob_client.patch(url, json={"edited_text": "x"}, headers=csrf_headers(bob_client)).status_code == 404
        assert bob_client.post(f"{url}/retry", headers=csrf_headers(bob_client)).status_code == 404
        assert bob_client.delete(url, headers=csrf_headers(bob_client)).status_code == 404
    assert bob_client.get(_docs(ada_app)).status_code == 404
    assert bob_client.post(_docs(ada_app), json={"kind": "interview_prep"},
                           headers=csrf_headers(bob_client)).status_code == 404
    assert bob_client.get(_docs(bob_app)).json()["items"] == []
    # A second application of the owner does not expose the draft either.
    other = _application(ada_client, job_title="Data Engineer")
    assert ada_client.get(f"{_docs(other)}/{document['id']}").status_code == 404


def test_state_changes_require_csrf(ada: tuple[TestClient, User], copilot_llm: LLMSwitch) -> None:
    client, _ = ada
    copilot_llm.install(GOOD_LETTER)
    app_id = _application(client)
    document = _generate(client, app_id)
    url = f"{_docs(app_id)}/{document['id']}"
    assert client.post(_docs(app_id), json={"kind": "cover_letter"}).status_code == 403
    assert client.patch(url, json={"edited_text": "x"}).status_code == 403
    assert client.post(f"{url}/retry").status_code == 403
    assert client.delete(url).status_code == 403
    assert _read(client, app_id, document["id"])["is_edited"] is False


def test_anonymous_requests_are_rejected(client: TestClient) -> None:
    app_id = uuid.uuid4()
    assert client.get(_docs(str(app_id))).status_code == 401


# --------------------------------------------------------------------------- logging
def test_logs_carry_no_private_or_draft_text(ada: tuple[TestClient, User], copilot_llm: LLMSwitch,
                                             caplog: pytest.LogCaptureFixture) -> None:
    client, _ = ada
    bad = {"paragraphs": [{"sentences": FABRICATED}]}
    copilot_llm.install(GOOD_LETTER, bad, bad, bad)
    app_id = _application(client)
    with caplog.at_level(logging.DEBUG):
        document = _generate(client, app_id, recipient_name="Jordan Avery")
        client.patch(f"{_docs(app_id)}/{document['id']}", json={"edited_text": "Secret edit about Visionary AI"},
                     headers=csrf_headers(client))
        _generate(client, app_id)
    assert "Draft generated" in caplog.text and "code=llm_ungrounded" in caplog.text
    for private in (*PRIVATE, "Visionary AI", "MLflow", "Northwind", "Google", "Stanford", "Secret edit"):
        assert private not in caplog.text, private
