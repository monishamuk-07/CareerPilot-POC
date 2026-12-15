"""Application tracker API (Phase 7): creation, listing, updates, status history, deletion.

Covers ownership (every route and every link field), CSRF, validation, request limits and logging.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.application import Application, ApplicationStatusEvent
from app.models.ats_analysis import AtsAnalysis
from app.models.resume import Resume
from app.models.user import User
from app.tests.ats_factories import JD_TEXT, store_resume
from app.tests.helpers import csrf_headers, register
from app.tests.match_factories import seed_job

APPS = "/api/v1/applications"


def _account(make_client: Callable[[], TestClient], db: Session, email: str) -> tuple[TestClient, User]:
    client = make_client()
    assert register(client, email=email).status_code == 201
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    return client, user


@pytest.fixture
def ada(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    return _account(make_client, db, "ada@example.com")


@pytest.fixture
def bob(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    return _account(make_client, db, "bob@example.com")


def _custom(**values: Any) -> dict[str, Any]:
    return {"job_description": JD_TEXT, "job_title": "Backend Engineer", "company_name": "Acme"} | values


def _create(client: TestClient, body: dict[str, Any], expected: int = 201) -> dict[str, Any]:
    response = client.post(APPS, json=body, headers=csrf_headers(client))
    assert response.status_code == expected, response.text
    return dict(response.json())


def _analysis(db: Session, user: User, resume: Resume, **values: Any) -> AtsAnalysis:
    analysis = AtsAnalysis(**({
        "user_id": user.id, "resume_id": resume.id, "source_type": "custom", "job_description": JD_TEXT,
        "status": "succeeded", "overall_score": 72.5, "label": "good", "resume_fingerprint": "r" * 64,
        "jd_fingerprint": "j" * 64, "scoring_version": "v1",
    } | values))
    db.add(analysis)
    db.commit()
    return analysis


# --------------------------------------------------------------------------- create
def test_track_a_saved_job_once(ada: tuple[TestClient, User], db: Session) -> None:
    client, _ = ada
    job = seed_job(db, 1)
    first = _create(client, {"job_id": str(job.id)})
    assert first["created"] is True
    application = first["application"]
    assert application | {"job_title": job.title} == application  # copied from the job
    assert application["source_type"] == "job" and application["status"] == "saved"
    assert application["job_available"] is True and application["job_description"] is None
    assert [(e["from_status"], e["to_status"]) for e in application["events"]] == [(None, "saved")]

    again = _create(client, {"job_id": str(job.id)}, expected=200)
    assert again["created"] is False and again["application"]["id"] == application["id"]
    assert db.scalar(select(func.count()).select_from(Application)) == 1


def test_track_a_pasted_description(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    body = _create(client, _custom(status="applied", location=" London ", application_url="https://acme.example/jobs/1",
                                   notes="Referred by a friend.\nFollow up in a week."))
    application = body["application"]
    assert application["source_type"] == "custom" and application["job_id"] is None
    assert application["location"] == "London" and application["job_description"].startswith(JD_TEXT[:40])
    assert application["status"] == "applied" and application["applied_at"] is not None
    assert application["notes"] == "Referred by a friend.\nFollow up in a week."


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({}, 422),
        ({"job_id": str(uuid.uuid4()), "job_description": JD_TEXT}, 422),
        ({"job_description": JD_TEXT}, 422),  # no title
        (_custom(job_description="Too short."), 422),
        (_custom(application_url="javascript:alert(1)"), 422),
        (_custom(status="hired"), 422),
        (_custom(user_id=str(uuid.uuid4())), 422),  # unknown fields are rejected
        ({"job_id": str(uuid.uuid4())}, 404),
    ],
)
def test_invalid_creations(ada: tuple[TestClient, User], body: dict[str, Any], status: int) -> None:
    client, _ = ada
    assert client.post(APPS, json=body, headers=csrf_headers(client)).status_code == status


def test_job_details_cannot_be_overridden_for_a_saved_job(ada: tuple[TestClient, User], db: Session) -> None:
    client, _ = ada
    job = seed_job(db, 2)
    response = client.post(APPS, json={"job_id": str(job.id), "job_title": "CEO"}, headers=csrf_headers(client))
    assert response.status_code == 422


def test_links_must_belong_to_the_user(ada: tuple[TestClient, User], bob: tuple[TestClient, User],
                                       db: Session) -> None:
    client, _ = ada
    _, bob_user = bob
    bob_resume = store_resume(db, bob_user)
    bob_analysis = _analysis(db, bob_user, bob_resume)
    bob_job = seed_job(db, 3, owner=bob_user)  # private manual job
    for body, message in (
        (_custom(resume_id=str(bob_resume.id)), "Resume not found"),
        (_custom(ats_analysis_id=str(bob_analysis.id)), "ATS analysis not found"),
        ({"job_id": str(bob_job.id)}, "Job not found"),
    ):
        response = client.post(APPS, json=body, headers=csrf_headers(client))
        assert (response.status_code, response.json()["detail"]) == (404, message)
    assert db.scalar(select(func.count()).select_from(Application)) == 0


def test_own_links_are_shown(ada: tuple[TestClient, User], db: Session) -> None:
    client, user = ada
    resume = store_resume(db, user)
    job = seed_job(db, 4)
    analysis = _analysis(db, user, resume, job_id=job.id, source_type="job", job_description=None)
    other = _analysis(db, user, resume, overall_score=40.0, label="fair")  # unrelated pasted description
    application = _create(client, {"job_id": str(job.id), "resume_id": str(resume.id),
                                   "ats_analysis_id": str(analysis.id)})["application"]
    assert application["resume"]["id"] == str(resume.id)
    assert (application["ats_analysis_id"], application["ats_score"], application["ats_label"]) == (
        str(analysis.id), 72.5, "good")
    related = {item["id"]: item["linked"] for item in application["ats_analyses"]}
    assert related == {str(analysis.id): True}  # analyses of this job only
    assert str(other.id) not in related


# --------------------------------------------------------------------------- auth, CSRF, isolation
def test_requires_authentication(make_client: Callable[[], TestClient]) -> None:
    client = make_client()
    assert client.get(APPS).status_code == 401
    assert client.post(APPS, json=_custom()).status_code in (401, 403)


def test_state_changes_require_csrf(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    assert client.post(APPS, json=_custom()).status_code == 403
    assert client.patch(f"{APPS}/{application_id}", json={"notes": "x"}).status_code == 403
    assert client.post(f"{APPS}/{application_id}/status", json={"status": "applied"}).status_code == 403
    assert client.delete(f"{APPS}/{application_id}").status_code == 403
    bad = {"X-CSRF-Token": "forged"}
    assert client.delete(f"{APPS}/{application_id}", headers=bad).status_code == 403
    assert client.get(f"{APPS}/{application_id}").json()["status"] == "saved"


def test_other_users_applications_are_invisible(ada: tuple[TestClient, User], bob: tuple[TestClient, User]) -> None:
    ada_client, _ = ada
    bob_client, _ = bob
    application_id = _create(ada_client, _custom())["application"]["id"]
    headers = csrf_headers(bob_client)
    assert bob_client.get(f"{APPS}/{application_id}").status_code == 404
    assert bob_client.patch(f"{APPS}/{application_id}", json={"notes": "x"}, headers=headers).status_code == 404
    assert bob_client.post(f"{APPS}/{application_id}/status", json={"status": "applied"},
                           headers=headers).status_code == 404
    assert bob_client.delete(f"{APPS}/{application_id}", headers=headers).status_code == 404
    listing = bob_client.get(APPS).json()
    assert listing["total"] == 0 and sum(listing["counts"].values()) == 0
    assert ada_client.get(f"{APPS}/{application_id}").json()["status"] == "saved"
    assert ada_client.get(f"{APPS}/{uuid.uuid4()}").status_code == 404
    assert ada_client.get(f"{APPS}/not-a-uuid").status_code == 422


# --------------------------------------------------------------------------- listing
def test_list_counts_filters_search_and_paging(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    ids = {}
    for title, company, status in (("Backend Engineer", "Acme", "saved"), ("Data Engineer", "Globex", "applied"),
                                   ("ML Engineer", "100% Remote_Co", "applied"), ("Designer", "Initech", "rejected")):
        ids[title] = _create(client, _custom(job_title=title, company_name=company, status=status))["application"]["id"]

    listing = client.get(APPS).json()
    assert listing["total"] == 4 and listing["counts"] == {"saved": 1, "applied": 2, "assessment": 0, "interview": 0,
                                                           "offered": 0, "rejected": 1, "withdrawn": 0}
    applied = client.get(APPS, params=[("status", "applied"), ("status", "rejected")]).json()
    assert {item["job_title"] for item in applied["items"]} == {"Data Engineer", "ML Engineer", "Designer"}
    assert applied["counts"]["saved"] == 1  # counts ignore the filter
    assert [i["job_title"] for i in client.get(APPS, params={"q": "globex"}).json()["items"]] == ["Data Engineer"]
    # % and _ are literal characters in a search, not wildcards.
    assert [i["job_title"] for i in client.get(APPS, params={"q": "100%"}).json()["items"]] == ["ML Engineer"]
    assert client.get(APPS, params={"q": "e_r"}).json()["total"] == 0
    page = client.get(APPS, params={"page_size": 3, "page": 2}).json()
    assert (page["total"], page["total_pages"], len(page["items"])) == (4, 2, 1)
    assert client.get(APPS, params={"status": "hired"}).status_code == 422
    assert client.get(APPS, params={"page_size": 51}).status_code == 422


def test_next_step_sort_puts_upcoming_first(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    soon, later, none = (_create(client, _custom(job_title=t))["application"]["id"] for t in ("Soon", "Later", "None"))
    headers = csrf_headers(client)
    base = datetime.now(UTC)
    client.patch(f"{APPS}/{later}", json={"next_step_at": (base + timedelta(days=5)).isoformat()}, headers=headers)
    client.patch(f"{APPS}/{soon}", json={"next_step_at": (base + timedelta(days=1)).isoformat(),
                                         "next_step": "Technical interview"}, headers=headers)
    titles = [item["job_title"] for item in client.get(APPS, params={"sort": "next_step"}).json()["items"]]
    assert titles == ["Soon", "Later", "None"]
    assert none


# --------------------------------------------------------------------------- updates
def test_update_notes_links_and_dates(ada: tuple[TestClient, User], bob: tuple[TestClient, User], db: Session) -> None:
    client, user = ada
    _, bob_user = bob
    application_id = _create(client, _custom())["application"]["id"]
    resume = store_resume(db, user)
    analysis = _analysis(db, user, resume)
    headers = csrf_headers(client)
    patched = client.patch(f"{APPS}/{application_id}", headers=headers, json={
        "notes": "  Call recruiter  ", "resume_id": str(resume.id), "ats_analysis_id": str(analysis.id),
        "next_step": "Phone screen", "next_step_at": "2027-01-10T09:00:00+00:00",
    })
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["notes"] == "Call recruiter" and body["resume"]["id"] == str(resume.id)
    assert body["ats_analyses"][0]["linked"] is True and body["next_step"] == "Phone screen"

    # Unlinking and clearing with null.
    cleared = client.patch(f"{APPS}/{application_id}", headers=headers,
                           json={"resume_id": None, "ats_analysis_id": None, "notes": None}).json()
    assert cleared["resume"] is None and cleared["ats_analysis_id"] is None and cleared["notes"] is None

    bob_resume = store_resume(db, bob_user)
    bob_analysis = _analysis(db, bob_user, bob_resume)
    assert client.patch(f"{APPS}/{application_id}", headers=headers,
                        json={"resume_id": str(bob_resume.id)}).status_code == 404
    assert client.patch(f"{APPS}/{application_id}", headers=headers,
                        json={"ats_analysis_id": str(bob_analysis.id)}).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"job_title": None},
        {"job_description": None},
        {"job_description": "short"},
        {"next_step_at": "2027-01-10T09:00:00"},  # no time zone
        {"applied_at": "2999-01-01T00:00:00+00:00"},  # in the future
        {"notes": "x" * 10_001},
        {"status": "applied"},  # status changes have their own endpoint
    ],
)
def test_invalid_updates(ada: tuple[TestClient, User], body: dict[str, Any]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    assert client.patch(f"{APPS}/{application_id}", json=body, headers=csrf_headers(client)).status_code == 422


def test_saved_job_details_are_read_only(ada: tuple[TestClient, User], db: Session) -> None:
    client, _ = ada
    application_id = _create(client, {"job_id": str(seed_job(db, 5).id)})["application"]["id"]
    response = client.patch(f"{APPS}/{application_id}", json={"company_name": "Other"}, headers=csrf_headers(client))
    assert response.status_code == 422
    edited = client.patch(f"{APPS}/{application_id}", json={"notes": "ok"}, headers=csrf_headers(client))
    assert edited.status_code == 200


def test_custom_details_can_be_edited(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    body = client.patch(f"{APPS}/{application_id}", headers=csrf_headers(client), json={
        "job_title": "Senior Backend Engineer", "company_name": None, "job_description": JD_TEXT + "\nExtra line.",
    }).json()
    assert body["job_title"] == "Senior Backend Engineer" and body["company_name"] is None
    assert body["job_description"].endswith("Extra line.")


# --------------------------------------------------------------------------- status history
def test_status_changes_are_recorded(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    headers = csrf_headers(client)
    applied_on = (datetime.now(UTC) - timedelta(days=3)).replace(microsecond=0)
    applied = client.post(f"{APPS}/{application_id}/status", headers=headers,
                          json={"status": "applied", "occurred_at": applied_on.isoformat(), "note": "Via website"})
    assert applied.status_code == 200, applied.text
    assert datetime.fromisoformat(applied.json()["applied_at"]) == applied_on
    for status in ("assessment", "interview", "rejected", "interview"):  # a rejection can be reopened
        assert client.post(f"{APPS}/{application_id}/status", json={"status": status},
                           headers=headers).status_code == 200
    detail = client.get(f"{APPS}/{application_id}").json()
    assert detail["status"] == "interview"
    history = [(event["from_status"], event["to_status"]) for event in reversed(detail["events"])]
    assert history == [(None, "saved"), ("saved", "applied"), ("applied", "assessment"),
                       ("assessment", "interview"), ("interview", "rejected"), ("rejected", "interview")]
    assert next(e for e in detail["events"] if e["to_status"] == "applied")["note"] == "Via website"
    assert datetime.fromisoformat(detail["applied_at"]) == applied_on  # not moved by later changes


@pytest.mark.parametrize(
    "body",
    [
        {"status": "saved"},  # already saved
        {"status": "offered", "occurred_at": "2999-01-01T00:00:00+00:00"},
        {"status": "offered", "occurred_at": "1990-01-01T00:00:00+00:00"},
        {"status": "offered", "occurred_at": "2026-01-01T00:00:00"},
        {"status": "hired"},
        {"status": "offered", "note": "x" * 1001},
    ],
)
def test_invalid_status_changes(ada: tuple[TestClient, User], body: dict[str, Any]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    response = client.post(f"{APPS}/{application_id}/status", json=body, headers=csrf_headers(client))
    assert response.status_code == 422
    assert len(client.get(f"{APPS}/{application_id}").json()["events"]) == 1


# --------------------------------------------------------------------------- deletion and removed links
def test_delete_removes_history(ada: tuple[TestClient, User], db: Session) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    client.post(f"{APPS}/{application_id}/status", json={"status": "applied"}, headers=csrf_headers(client))
    assert client.delete(f"{APPS}/{application_id}", headers=csrf_headers(client)).status_code == 204
    assert client.get(f"{APPS}/{application_id}").status_code == 404
    assert db.scalar(select(func.count()).select_from(ApplicationStatusEvent)) == 0


def test_removed_job_and_resume_keep_the_application(ada: tuple[TestClient, User], db: Session) -> None:
    client, user = ada
    job = seed_job(db, 6)
    resume = store_resume(db, user)
    application_id = _create(client, {"job_id": str(job.id), "resume_id": str(resume.id)})["application"]["id"]
    job.is_active = False
    db.commit()
    assert client.get(f"{APPS}/{application_id}").json()["job_available"] is False
    db.delete(job)
    db.delete(resume)
    db.commit()
    detail = client.get(f"{APPS}/{application_id}").json()
    assert detail["job_id"] is None and detail["resume"] is None
    assert detail["job_title"] == job.title and detail["job_available"] is False


# --------------------------------------------------------------------------- limits and logs
def test_oversized_bodies_are_rejected_early(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]
    huge = "x" * 600_000
    assert client.patch(f"{APPS}/{application_id}", json={"notes": huge}, headers=csrf_headers(client)).status_code == 413
    assert client.post(APPS, json=_custom(job_description=huge), headers=csrf_headers(client)).status_code == 413


def test_write_rate_limit(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    application_id = _create(client, _custom())["application"]["id"]  # 1 write
    statuses = [client.patch(f"{APPS}/{application_id}", json={"notes": f"n{i}"}, headers=csrf_headers(client)).status_code
                for i in range(60)]
    assert statuses[:59] == [200] * 59 and statuses[59] == 429


def test_logs_never_contain_notes_or_descriptions(ada: tuple[TestClient, User],
                                                 caplog: pytest.LogCaptureFixture) -> None:
    client, _ = ada
    caplog.set_level(logging.DEBUG)
    application_id = _create(client, _custom(notes="PRIVATE-NOTE"))["application"]["id"]
    client.patch(f"{APPS}/{application_id}", json={"notes": "PRIVATE-NOTE-2"}, headers=csrf_headers(client))
    client.post(f"{APPS}/{application_id}/status", json={"status": "applied", "note": "PRIVATE-EVENT"},
                headers=csrf_headers(client))
    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "Application created" in messages
    for secret in ("PRIVATE", JD_TEXT[:30], "Backend Engineer", "Acme"):
        assert secret not in messages


def test_size_limit_needs_exactly_one_path_rule() -> None:
    from app.api.middleware import UploadSizeLimitMiddleware

    async def app(scope: Any, receive: Any, send: Any) -> None:  # pragma: no cover - never called
        return None

    with pytest.raises(ValueError):
        UploadSizeLimitMiddleware(app, max_file_bytes=1)
    with pytest.raises(ValueError):
        UploadSizeLimitMiddleware(app, path="/a", path_prefix="/b", max_file_bytes=1)
    limited = UploadSizeLimitMiddleware(app, path_prefix="/api/v1/applications/", max_file_bytes=1)
    assert limited._applies("/api/v1/applications") and limited._applies("/api/v1/applications/x/status")
    assert not limited._applies("/api/v1/applicationsx")
