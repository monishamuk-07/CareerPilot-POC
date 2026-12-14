"""Job match API: authentication, CSRF, ownership, refresh flow, pagination, filters, validation."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.job_match import MatchRun
from app.models.user import User
from app.services.match_runtime import MatchRuntime
from app.tests.helpers import PROFILES, csrf_headers, register
from app.tests.match_factories import BACKEND_PROFILE, FRONTEND_DESCRIPTION, NURSE_DESCRIPTION, seed_job

MATCHES = "/api/v1/matches"


def _signed_in(make_client: Callable[[], TestClient], email: str = "ada@example.com", profile: bool = True) -> TestClient:
    client = make_client()
    assert register(client, email=email).status_code == 201
    if profile:
        response = client.patch(f"{PROFILES}/me", json=BACKEND_PROFILE, headers=csrf_headers(client))
        assert response.status_code == 200
    return client


def _refresh(client: TestClient) -> dict[str, Any]:
    response = client.post(f"{MATCHES}/refresh", headers=csrf_headers(client))
    assert response.status_code == 202, response.text
    return response.json()


@pytest.fixture
def jobs(db: Session) -> dict[str, Any]:
    return {
        "backend": seed_job(db, 1),
        "frontend": seed_job(db, 2, title="Frontend Developer", description_html=FRONTEND_DESCRIPTION,
                             location="Paris, France"),
        "nurse": seed_job(db, 3, title="Registered Nurse", description_html=NURSE_DESCRIPTION),
    }


# --------------------------------------------------------------------------- authentication and CSRF
@pytest.mark.parametrize(
    ("method", "path"),
    [("get", MATCHES), ("get", f"{MATCHES}/summary"), ("post", f"{MATCHES}/refresh"),
     ("get", f"{MATCHES}/00000000-0000-0000-0000-000000000000"),
     ("get", f"{MATCHES}/runs/00000000-0000-0000-0000-000000000000")],
)
def test_every_endpoint_requires_sign_in(client: TestClient, method: str, path: str) -> None:
    assert getattr(client, method)(path).status_code == 401


def test_refresh_requires_the_csrf_token(make_client: Callable[[], TestClient]) -> None:
    client = _signed_in(make_client)
    assert client.post(f"{MATCHES}/refresh").status_code == 403


def test_refresh_needs_profile_content(make_client: Callable[[], TestClient], jobs: dict[str, Any]) -> None:
    client = _signed_in(make_client, profile=False)
    response = client.post(f"{MATCHES}/refresh", headers=csrf_headers(client))
    assert response.status_code == 409
    summary = client.get(f"{MATCHES}/summary").json()
    assert (summary["has_profile"], summary["profile_ready"], summary["total_matches"]) == (False, False, 0)


# --------------------------------------------------------------------------- refresh flow
def test_refresh_list_detail_and_summary(make_client: Callable[[], TestClient], jobs: dict[str, Any]) -> None:
    client = _signed_in(make_client)
    accepted = _refresh(client)
    assert accepted["created"] is True and accepted["mode"] == "inline"

    run = client.get(f"{MATCHES}/runs/{accepted['run']['id']}").json()
    assert run["status"] == "succeeded" and run["matches_saved"] == 3

    listing = client.get(MATCHES).json()
    assert (listing["total"], listing["page"], listing["page_size"], listing["total_pages"], listing["sort"]) == (
        3, 1, 20, 1, "score"
    )
    scores = [item["overall_score"] for item in listing["items"]]
    assert scores == sorted(scores, reverse=True)
    top = listing["items"][0]
    assert top["job"]["id"] == str(jobs["backend"].id)
    assert top["job"]["title"] == "Senior Backend Engineer"
    assert top["label"] in {"strong", "good", "fair", "low"}
    assert set(top["components"]) == {"semantic", "skills", "experience"}
    assert top["components"]["semantic"]["weight"] == 0.6
    assert top["matched_skills"] == ["Python", "SQL"] and top["missing_skills"] == ["Kubernetes"]
    assert top["explanation"] and top["is_stale"] is False

    detail = client.get(f"{MATCHES}/{top['id']}").json()
    assert detail["skills"]["basis"] == "required_and_preferred"
    assert {row["skill"]: row["status"] for row in detail["skills"]["required"]} == {"Python": "matched", "SQL": "matched"}
    assert detail["experience"]["fit"] == "meets"
    assert detail["experience"]["relevant_roles"][0]["job_title"] == "Backend Engineer"
    assert "not a hiring probability" in detail["formula"]["description"]
    assert "embedding" not in detail and "profile_hash" not in detail

    nurse = next(item for item in listing["items"] if item["job"]["title"] == "Registered Nurse")
    assert nurse["unknown_components"] == ["skills", "experience"]
    assert nurse["data_completeness"] == 0.6

    summary = client.get(f"{MATCHES}/summary").json()
    assert summary["total_matches"] == 3 and summary["profile_ready"] is True
    assert sum(summary["by_label"].values()) == 3
    assert summary["last_run"]["status"] == "succeeded" and summary["active_run"] is None
    assert summary["stale_matches"] == 0 and summary["stale_reasons"] == []
    assert {"name": "Kubernetes", "count": 1} in summary["top_missing_skills"]
    assert summary["embedding"]["dimensions"] == 384
    assert summary["active_jobs"] == 3


def test_refresh_reuses_an_active_run(
    make_client: Callable[[], TestClient], db: Session, jobs: dict[str, Any]
) -> None:
    client = _signed_in(make_client)
    account = db.scalar(select(User).where(User.email == "ada@example.com"))
    assert account is not None
    queued = MatchRun(user_id=account.id, status="queued", trigger="manual")
    db.add(queued)
    db.commit()

    accepted = _refresh(client)
    assert accepted["created"] is False and accepted["run"]["id"] == str(queued.id)
    assert client.get(f"{MATCHES}/summary").json()["active_run"]["id"] == str(queued.id)


def test_profile_change_marks_matches_stale(make_client: Callable[[], TestClient], jobs: dict[str, Any]) -> None:
    client = _signed_in(make_client)
    _refresh(client)
    client.patch(f"{PROFILES}/me", json={"summary": {"headline": "Data engineer"}}, headers=csrf_headers(client))
    summary = client.get(f"{MATCHES}/summary").json()
    assert summary["stale_matches"] == 3 and summary["stale_reasons"] == ["profile_changed"]
    assert all(item["is_stale"] for item in client.get(MATCHES).json()["items"])


def test_inactive_jobs_are_not_listed_as_matches(
    make_client: Callable[[], TestClient], db: Session, jobs: dict[str, Any]
) -> None:
    client = _signed_in(make_client)
    _refresh(client)
    jobs["backend"].is_active = False
    db.commit()
    titles = [item["job"]["title"] for item in client.get(MATCHES).json()["items"]]
    assert "Senior Backend Engineer" not in titles and len(titles) == 2
    assert client.get(f"{MATCHES}/summary").json()["total_matches"] == 2


def test_queue_unavailable_fails_the_run_and_returns_503(
    make_client: Callable[[], TestClient], match_runtime: MatchRuntime, jobs: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.workers.tasks import refresh_matches_task

    celery_settings = match_runtime.settings.model_copy(update={"match_processing_mode": "celery"})
    monkeypatch.setattr(match_runtime, "settings", celery_settings)

    def broker_down(**kwargs: Any) -> None:
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(refresh_matches_task, "apply_async", broker_down)
    client = _signed_in(make_client)
    response = client.post(f"{MATCHES}/refresh", headers=csrf_headers(client))
    assert response.status_code == 503
    last = client.get(f"{MATCHES}/summary").json()["last_run"]
    assert (last["status"], last["error_code"]) == ("failed", "queue_unavailable")


def test_refresh_is_rate_limited(make_client: Callable[[], TestClient]) -> None:
    client = _signed_in(make_client)
    codes = [client.post(f"{MATCHES}/refresh", headers=csrf_headers(client)).status_code for _ in range(11)]
    assert codes[:10] == [202] * 10
    assert codes[10] == 429


# --------------------------------------------------------------------------- ownership
def test_users_cannot_see_each_others_matches_or_runs(
    make_client: Callable[[], TestClient], jobs: dict[str, Any]
) -> None:
    ada = _signed_in(make_client)
    run_id = _refresh(ada)["run"]["id"]
    match_id = ada.get(MATCHES).json()["items"][0]["id"]

    grace = _signed_in(make_client, email="grace@example.com")
    assert grace.get(MATCHES).json()["total"] == 0
    assert grace.get(f"{MATCHES}/{match_id}").status_code == 404
    assert grace.get(f"{MATCHES}/runs/{run_id}").status_code == 404
    summary = grace.get(f"{MATCHES}/summary").json()
    assert summary["total_matches"] == 0 and summary["last_run"] is None


# --------------------------------------------------------------------------- pagination, sorting, filters
def test_pagination_metadata(make_client: Callable[[], TestClient], db: Session) -> None:
    for index in range(5):
        seed_job(db, index, title=f"Python Developer {index}")
    client = _signed_in(make_client)
    _refresh(client)
    first = client.get(MATCHES, params={"page_size": 2}).json()
    third = client.get(MATCHES, params={"page_size": 2, "page": 3}).json()
    beyond = client.get(MATCHES, params={"page_size": 2, "page": 9}).json()
    assert (first["total"], first["total_pages"], len(first["items"])) == (5, 3, 2)
    assert len(third["items"]) == 1
    assert beyond["items"] == [] and beyond["total"] == 5
    ids = [item["id"] for page in (1, 2, 3) for item in client.get(MATCHES, params={"page_size": 2, "page": page}).json()["items"]]
    assert len(set(ids)) == 5


def test_filters_and_sorting(make_client: Callable[[], TestClient], jobs: dict[str, Any], db: Session) -> None:
    jobs["frontend"].workplace_type = "remote"
    jobs["frontend"].country = "FR"
    db.commit()
    client = _signed_in(make_client)
    _refresh(client)
    items = client.get(MATCHES).json()["items"]
    top_score = items[0]["overall_score"]

    high = client.get(MATCHES, params={"min_score": top_score}).json()
    assert [item["job"]["title"] for item in high["items"]] == ["Senior Backend Engineer"]
    remote = client.get(MATCHES, params={"workplace_type": "remote"}).json()
    assert [item["job"]["title"] for item in remote["items"]] == ["Frontend Developer"]
    assert client.get(MATCHES, params={"country": "fr"}).json()["total"] == 1
    labels = client.get(MATCHES, params=[("label", "low"), ("label", "fair")]).json()
    assert all(item["label"] in {"low", "fair"} for item in labels["items"])
    assert client.get(MATCHES, params={"employment_type": "internship"}).json()["total"] == 0
    newest = client.get(MATCHES, params={"sort": "newest"}).json()
    assert newest["sort"] == "newest" and newest["total"] == 3


@pytest.mark.parametrize(
    "params",
    [{"page": 0}, {"page_size": 51}, {"min_score": 101}, {"sort": "random"}, {"label": "excellent"},
     {"workplace_type": "moon"}, {"country": "France"}, {"unexpected": "1"}],
)
def test_invalid_query_parameters_are_rejected(make_client: Callable[[], TestClient], params: dict[str, Any]) -> None:
    client = _signed_in(make_client, profile=False)
    assert client.get(MATCHES, params=params).status_code == 422


def test_unknown_match_returns_404(make_client: Callable[[], TestClient]) -> None:
    client = _signed_in(make_client, profile=False)
    assert client.get(f"{MATCHES}/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get(f"{MATCHES}/not-a-uuid").status_code == 422
