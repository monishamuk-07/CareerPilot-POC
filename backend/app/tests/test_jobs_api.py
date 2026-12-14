"""Job discovery API: search, filters, details, manual jobs, ownership, ingestion endpoints."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.job_discovery.normalization import normalize_source_job
from app.job_sources.base import FeedResult, JobProvider, SourceJob
from app.models.job import Job, JobSourceListing
from app.models.job_ingestion_run import JobIngestionRun
from app.models.user import User
from app.tests.helpers import csrf_headers, register
from app.tests.job_factories import FakeJobProvider, aggregator_job, source_job

JOBS = "/api/v1/jobs"
NOW = datetime.now(UTC)


def seed(db: Session, listing: SourceJob, **job_overrides: Any) -> Job:
    """Store one provider job directly (as ingestion would)."""
    item = normalize_source_job(listing)
    job = Job(**item.column_values(), owner_user_id=None, last_seen_at=NOW)
    for name, value in job_overrides.items():
        setattr(job, name, value)
    db.add(job)
    db.flush()
    db.add(JobSourceListing(
        job_id=job.id, source=item.source, source_job_id=item.source_job_id, source_feed=item.feed,
        source_url=item.source_url, application_url=item.application_url, payload_hash=item.payload_hash,
        match_method="new", is_active=job.is_active, first_seen_at=NOW, last_seen_at=NOW,
    ))
    db.commit()
    return job


def _job(index: int, **overrides: Any) -> SourceJob:
    return source_job(source_job_id=f"seed-{index}", source_url=None, application_url=None, **overrides)


@pytest.fixture
def user_client(make_client: Callable[[], TestClient]) -> TestClient:
    client = make_client()
    assert register(client).status_code == 201
    return client


def _make_admin(db: Session, email: str = "ada@example.com") -> None:
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    user.is_admin = True
    db.commit()


def _manual_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Machine Learning Engineer",
        "company_name": "Example Robotics",
        "description": "Responsibilities:\n- Train models with PyTorch\n- Deploy to AWS\n\nRequirements:\n"
                       "- 3+ years of experience with Python\n- Docker is a plus",
        "location": "Remote - Canada",
        "employment_type": "full_time",
        "application_url": "https://careers.example.com/jobs/42",
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------------- authentication
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", JOBS), ("GET", f"{JOBS}/filters"), ("GET", f"{JOBS}/sources"), ("GET", f"{JOBS}/ingestion-status"),
     ("POST", f"{JOBS}/manual"), ("POST", f"{JOBS}/ingest"),
     ("GET", f"{JOBS}/00000000-0000-0000-0000-000000000000")],
    ids=["list", "filters", "sources", "status", "manual", "ingest", "detail"],
)
def test_every_job_endpoint_requires_sign_in(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


# ---------------------------------------------------------------------- search and filters
def test_search_matches_title_company_and_description(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, title="Data Engineer", company_name="Northwind"))
    seed(db, _job(2, title="Product Designer", company_name="Contoso",
                  description_html="<p>Design dashboards for data teams.</p>"))
    seed(db, _job(3, title="Accountant", company_name="Fabrikam", description_html="<p>Ledgers.</p>"))

    titles = lambda query: sorted(item["title"] for item in user_client.get(JOBS, params={"q": query}).json()["items"])  # noqa: E731
    assert titles("data") == ["Data Engineer", "Product Designer"]
    assert titles("northwind") == ["Data Engineer"]
    assert titles("data engineer") == ["Data Engineer"]  # every term must match
    assert titles("100%_") == []  # LIKE wildcards are escaped


def test_relevance_sort_prefers_title_matches(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, title="Office Manager", description_html="<p>Support our Python team's office.</p>"))
    seed(db, _job(2, title="Python Developer", description_html="<p>Write services.</p>"),
         posted_at=NOW - timedelta(days=30))

    body = user_client.get(JOBS, params={"q": "python", "sort": "relevance"}).json()
    assert body["sort"] == "relevance"
    assert [item["title"] for item in body["items"]] == ["Python Developer", "Office Manager"]

    newest = user_client.get(JOBS, params={"q": "python", "sort": "newest"}).json()
    assert [item["title"] for item in newest["items"]] == ["Office Manager", "Python Developer"]


def test_relevance_without_a_query_falls_back_to_newest(user_client: TestClient) -> None:
    assert user_client.get(JOBS, params={"sort": "relevance"}).json()["sort"] == "newest"


def test_filters_change_the_results(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, title="Remote Engineer", location="Remote - US", employment_type="full_time"))
    seed(db, _job(2, title="Berlin Engineer", location="Berlin, Germany", workplace_type="on-site",
                  employment_type="contract"))
    seed(db, _job(3, title="Intern", location="Toronto, ON", employment_type="Intern",
                  description_html="<p>Internship for students.</p>"))

    def titles(**params: Any) -> list[str]:
        response = user_client.get(JOBS, params=params)
        assert response.status_code == 200, response.text
        return sorted(item["title"] for item in response.json()["items"])

    assert titles(location="berlin") == ["Berlin Engineer"]
    assert titles(country="de") == ["Berlin Engineer"]
    assert titles(country="CA") == ["Intern"]
    assert titles(employment_type=["full_time", "internship"]) == ["Intern", "Remote Engineer"]
    assert titles(workplace_type="remote") == ["Remote Engineer"]
    assert titles(workplace_type=["onsite", "remote"]) == ["Berlin Engineer", "Remote Engineer"]


def test_experience_and_salary_filters_use_stated_values_only(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, title="Junior", description_html="<p>1-2 years of experience required.</p>"))
    seed(db, _job(2, title="Senior"))  # 4+ years, €65k-€80k per year (from the description)
    seed(db, _job(3, title="Unstated", description_html="<p>Join us.</p>"))

    def titles(**params: Any) -> list[str]:
        return sorted(item["title"] for item in user_client.get(JOBS, params=params).json()["items"])

    assert titles(experience_min=0, experience_max=2) == ["Junior"]
    assert titles(experience_min=5) == ["Senior"]  # "4+ years" overlaps 5 and more
    assert titles(experience_max=3) == ["Junior"]
    assert titles(salary_min=70000) == ["Senior"]
    assert titles(salary_min=70000, salary_currency="usd") == []
    assert titles(salary_min=90000) == []
    assert titles(salary_interval="year") == ["Senior"]


def test_posted_within_and_source_filters(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, title="Fresh"), posted_at=NOW - timedelta(days=1))
    seed(db, _job(2, title="Old"), posted_at=NOW - timedelta(days=40))
    seed(db, aggregator_job(source_job_id="a1", title="From Adzuna", company_name="Other Co"))

    def titles(**params: Any) -> list[str]:
        return sorted(item["title"] for item in user_client.get(JOBS, params=params).json()["items"])

    assert "Old" not in titles(posted_within_days=7)
    assert titles(source="adzuna") == ["From Adzuna"]
    summary = user_client.get(JOBS, params={"source": "adzuna"}).json()["items"][0]
    assert summary["attribution"] == "Jobs by Adzuna" and summary["description_is_snippet"]
    assert summary["application_url_kind"] == "aggregator"


def test_pagination_metadata_and_stable_order(user_client: TestClient, db: Session) -> None:
    for index in range(5):
        seed(db, _job(index, title=f"Role {index}"), posted_at=NOW - timedelta(days=index))

    first = user_client.get(JOBS, params={"page_size": 2}).json()
    assert (first["total"], first["total_pages"], first["page"], first["page_size"]) == (5, 3, 1, 2)
    assert [item["title"] for item in first["items"]] == ["Role 0", "Role 1"]
    last = user_client.get(JOBS, params={"page_size": 2, "page": 3}).json()
    assert [item["title"] for item in last["items"]] == ["Role 4"]
    beyond = user_client.get(JOBS, params={"page_size": 2, "page": 9}).json()
    assert beyond["items"] == [] and beyond["total"] == 5


@pytest.mark.parametrize(
    "params",
    [
        {"page": 0}, {"page_size": 51}, {"employment_type": "permanent"}, {"workplace_type": "space"},
        {"country": "Germany"}, {"experience_min": 5, "experience_max": 2}, {"salary_min": -1},
        {"sort": "salary"}, {"scope": "everyone"}, {"unknown": "1"}, {"q": "x" * 201}, {"source": "a b"},
    ],
    ids=["page", "page_size", "employment", "workplace", "country", "experience", "salary", "sort", "scope",
         "unknown", "q", "source"],
)
def test_invalid_query_parameters_are_rejected(user_client: TestClient, params: dict[str, Any]) -> None:
    assert user_client.get(JOBS, params=params).status_code == 422


def test_inactive_and_expired_jobs_are_not_listed(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, title="Open"))
    closed = seed(db, _job(2, title="Closed"), is_active=False, deactivated_at=NOW)
    expired = seed(db, _job(3, title="Expired"), expires_at=NOW - timedelta(hours=1))

    items = user_client.get(JOBS).json()["items"]
    assert [item["title"] for item in items] == ["Open"]

    detail = user_client.get(f"{JOBS}/{closed.id}").json()
    assert detail["is_active"] is False and detail["deactivated_at"] is not None
    # An expired job is never presented as active, even before the next sweep.
    assert user_client.get(f"{JOBS}/{expired.id}").json()["is_active"] is False


def test_filter_options_count_visible_active_jobs(user_client: TestClient, db: Session) -> None:
    seed(db, _job(1, location="Berlin, Germany"))
    seed(db, _job(2, location="Munich, Germany"))
    seed(db, _job(3, location="Remote - US"))
    seed(db, _job(4, location="Paris, France"), is_active=False)

    body = user_client.get(f"{JOBS}/filters").json()
    assert body["total_active"] == 3
    assert body["countries"] == [{"value": "DE", "label": "DE", "count": 2}, {"value": "US", "label": "US", "count": 1}]
    assert {option["value"] for option in body["sources"]} == {"greenhouse"}


# ---------------------------------------------------------------------- details
def test_job_detail_has_description_skills_and_attribution(user_client: TestClient, db: Session) -> None:
    job = seed(db, source_job())
    response = user_client.get(f"{JOBS}/{job.id}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    detail = response.json()
    assert detail["responsibilities"][0] == "Design and build REST APIs in Python and FastAPI"
    assert detail["required_skills"] == ["Python", "SQL"] and detail["preferred_skills"] == ["Kubernetes"]
    assert detail["field_sources"]["salary"] == {"origin": "extracted", "source": "greenhouse"}
    assert detail["sources"][0]["source_label"] == "Greenhouse"
    assert detail["sources"][0]["source_url"] == "https://boards.greenhouse.io/example/jobs/1001"
    assert detail["application_url_kind"] == "employer"
    assert "<" not in detail["description"]


def test_unknown_or_malformed_job_ids(user_client: TestClient) -> None:
    assert user_client.get(f"{JOBS}/00000000-0000-0000-0000-000000000000").status_code == 404
    assert user_client.get(f"{JOBS}/not-a-uuid").status_code == 422


# ---------------------------------------------------------------------- manual jobs and ownership
def test_manual_job_is_normalised_and_private(make_client: Callable[[], TestClient], db: Session) -> None:
    owner, other = make_client(), make_client()
    register(owner)
    register(other, email="grace@example.com")

    response = owner.post(f"{JOBS}/manual", json=_manual_body(), headers=csrf_headers(owner))

    assert response.status_code == 201, response.text
    job = response.json()
    assert job["is_manual"] and job["source_label"] == "Added by you"
    assert job["application_url_kind"] == "unverified"
    assert job["country"] == "CA" and job["workplace_type"] == "remote"
    assert job["employment_type"] == "full_time"
    assert job["field_sources"]["employment_type"] == {"origin": "user", "source": "manual"}
    assert job["field_sources"]["skills"]["origin"] == "extracted"
    assert job["required_skills"] == ["Python"] and job["preferred_skills"] == ["Docker"]
    assert job["experience_min"] == 3
    assert job["responsibilities"] == ["Train models with PyTorch", "Deploy to AWS"]

    # Visible to the owner only, in search and in details.
    assert [item["id"] for item in owner.get(JOBS, params={"scope": "mine"}).json()["items"]] == [job["id"]]
    assert other.get(JOBS).json()["items"] == []
    assert other.get(f"{JOBS}/{job['id']}").status_code == 404
    assert other.delete(f"{JOBS}/{job['id']}", headers=csrf_headers(other)).status_code == 404

    assert owner.delete(f"{JOBS}/{job['id']}", headers=csrf_headers(owner)).status_code == 204
    assert owner.get(f"{JOBS}/{job['id']}").status_code == 404


def test_shared_jobs_cannot_be_deleted_by_users(user_client: TestClient, db: Session) -> None:
    job = seed(db, source_job())
    assert user_client.delete(f"{JOBS}/{job.id}", headers=csrf_headers(user_client)).status_code == 403
    assert db.get(Job, job.id) is not None


def test_manual_job_ignores_client_supplied_owner_fields(user_client: TestClient) -> None:
    body = _manual_body(owner_user_id="00000000-0000-0000-0000-000000000001")
    assert user_client.post(f"{JOBS}/manual", json=body, headers=csrf_headers(user_client)).status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"application_url": "javascript:alert(1)"},
        {"application_url": "http://169.254.169.254/latest"},
        {"application_url": "https://user:pw@example.com/x"},
        {"title": ""},
        {"description": "too short"},
        {"description": "x" * 30_001},
        {"employment_type": "gig"},
        {"country": "Canada"},
        {"salary_min": 90000, "salary_max": 50000, "salary_currency": "USD"},
        {"salary_min": 90000},
    ],
    ids=["js-url", "metadata-url", "credentials-url", "empty-title", "short", "long", "employment", "country",
         "salary-range", "salary-currency"],
)
def test_manual_job_validation(user_client: TestClient, changes: dict[str, Any]) -> None:
    response = user_client.post(f"{JOBS}/manual", json=_manual_body(**changes), headers=csrf_headers(user_client))
    assert response.status_code == 422


def test_manual_job_requires_csrf(user_client: TestClient) -> None:
    assert user_client.post(f"{JOBS}/manual", json=_manual_body()).status_code == 403


def test_manual_job_html_is_stored_as_text(user_client: TestClient) -> None:
    body = _manual_body(description="<script>alert(1)</script> We need a Python engineer to build things. " * 2)
    job = user_client.post(f"{JOBS}/manual", json=body, headers=csrf_headers(user_client)).json()
    # Stored and returned as plain text: the frontend renders it as text, never as HTML.
    assert job["description"].startswith("<script>")


def test_oversized_manual_body_is_rejected_early(user_client: TestClient) -> None:
    body = _manual_body(description="x" * 400_000)  # above the 256 KB request cap
    response = user_client.post(f"{JOBS}/manual", json=body, headers=csrf_headers(user_client))
    assert response.status_code == 413
    assert response.json()["detail"] == "The job description is too long."


def test_manual_job_limit(user_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "job_manual_max_per_user", 1)
    headers = csrf_headers(user_client)
    assert user_client.post(f"{JOBS}/manual", json=_manual_body(), headers=headers).status_code == 201
    assert user_client.post(f"{JOBS}/manual", json=_manual_body(), headers=headers).status_code == 409


def test_manual_job_creation_is_rate_limited(user_client: TestClient) -> None:
    headers = csrf_headers(user_client)
    statuses = [
        user_client.post(f"{JOBS}/manual", json=_manual_body(title=f"Role {index}"), headers=headers).status_code
        for index in range(31)
    ]
    assert statuses[:30] == [201] * 30 and statuses[30] == 429


# ---------------------------------------------------------------------- sources and ingestion
def test_sources_endpoint_reports_configuration_without_secrets(
    user_client: TestClient, job_providers: dict[str, JobProvider], db: Session
) -> None:
    job_providers["greenhouse"] = FakeJobProvider()
    job_providers["adzuna"] = FakeJobProvider(name="adzuna", label="Adzuna", kind="aggregator",
                                              requires_credentials=True, attribution="Jobs by Adzuna",
                                              configured=False)
    db.add(JobIngestionRun(source="greenhouse", trigger="cli", status="succeeded", started_at=NOW,
                           finished_at=NOW, created=4, feed_errors=[]))
    db.commit()

    body = user_client.get(f"{JOBS}/sources").json()

    assert body["can_trigger"] is False and body["ingestion_mode"] == "inline"
    greenhouse, adzuna = body["sources"]
    assert greenhouse["configured"] and greenhouse["feeds"] == ["Example"]
    assert greenhouse["last_run"]["stats"]["created"] == 4 and greenhouse["last_success_at"] is not None
    assert adzuna["configured"] is False and adzuna["feeds"] == [] and adzuna["requires_credentials"]


def test_only_operators_can_start_ingestion(user_client: TestClient, job_providers: dict[str, JobProvider]) -> None:
    job_providers["greenhouse"] = FakeJobProvider()
    response = user_client.post(f"{JOBS}/ingest", json={}, headers=csrf_headers(user_client))
    assert response.status_code == 403


def test_operator_ingestion_runs_and_is_reported(
    user_client: TestClient, job_providers: dict[str, JobProvider], db: Session
) -> None:
    _make_admin(db)
    provider = FakeJobProvider().queue("greenhouse:example", FeedResult([source_job()]))
    job_providers["greenhouse"] = provider
    job_providers["adzuna"] = FakeJobProvider(name="adzuna", configured=False)

    assert user_client.post(f"{JOBS}/ingest", json={}, headers=csrf_headers(user_client)).json() == {
        "queued": ["greenhouse"], "skipped": {}, "mode": "inline"
    }
    # Inline mode runs after the response; TestClient waits for background tasks.
    status_body = user_client.get(f"{JOBS}/ingestion-status").json()
    assert status_body["running"] == []
    run = status_body["runs"][0]
    assert (run["source"], run["status"], run["trigger"]) == ("greenhouse", "succeeded", "manual")
    assert run["stats"]["created"] == 1
    assert user_client.get(JOBS).json()["total"] == 1
    assert user_client.get(f"{JOBS}/sources").json()["can_trigger"] is True


def test_ingest_request_validation(
    user_client: TestClient, job_providers: dict[str, JobProvider], db: Session
) -> None:
    _make_admin(db)
    job_providers["greenhouse"] = FakeJobProvider()
    job_providers["adzuna"] = FakeJobProvider(name="adzuna", configured=False)
    headers = csrf_headers(user_client)

    assert user_client.post(f"{JOBS}/ingest", json={"sources": ["linkedin"]}, headers=headers).status_code == 400
    assert user_client.post(f"{JOBS}/ingest", json={"sources": ["adzuna"]}, headers=headers).status_code == 400
    assert user_client.post(f"{JOBS}/ingest", json={}).status_code == 403  # CSRF


def test_running_source_is_not_queued_twice(
    user_client: TestClient, job_providers: dict[str, JobProvider], db: Session
) -> None:
    _make_admin(db)
    provider = FakeJobProvider()
    job_providers["greenhouse"] = provider
    db.add(JobIngestionRun(source="greenhouse", trigger="scheduled", status="running", started_at=NOW,
                           feed_errors=[]))
    db.commit()

    response = user_client.post(f"{JOBS}/ingest", json={}, headers=csrf_headers(user_client))
    assert response.status_code == 202
    assert response.json()["skipped"] == {"greenhouse": "already_running"} and provider.calls == []


def test_queue_failure_returns_503(
    user_client: TestClient, job_providers: dict[str, JobProvider], db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings
    from app.workers.tasks import ingest_jobs_task

    _make_admin(db)
    job_providers["greenhouse"] = FakeJobProvider()
    monkeypatch.setattr(get_settings(), "job_ingestion_mode", "celery")

    def broker_down(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("redis://secret@host unreachable")

    monkeypatch.setattr(ingest_jobs_task, "apply_async", broker_down)
    response = user_client.post(f"{JOBS}/ingest", json={}, headers=csrf_headers(user_client))
    assert response.status_code == 503 and "secret" not in response.text


def test_admin_flag_cannot_be_set_through_the_api(user_client: TestClient) -> None:
    response = user_client.patch("/api/v1/users/me", json={"is_admin": True}, headers=csrf_headers(user_client))
    assert response.status_code == 422
    assert user_client.get("/api/v1/auth/me").json()["is_admin"] is False


def test_search_is_rate_limited(user_client: TestClient) -> None:
    statuses = {user_client.get(JOBS).status_code for _ in range(120)}
    assert statuses == {200}
    response = user_client.get(JOBS)
    assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1
