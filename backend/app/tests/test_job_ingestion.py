"""Ingestion pipeline: persistence, deduplication, failure handling, deactivation, and task retries."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.job_discovery.dedup import conflicting_attributes, containment, descriptions_match
from app.job_discovery.normalization import normalize_source_job
from app.job_sources.base import FeedResult, FeedSpec, ProviderError
from app.models.job import Job, JobSourceListing
from app.models.job_ingestion_run import JobIngestionRun, RunTrigger
from app.services.job_ingestion import EMPTY_FEED_GUARD, JobIngestionService, RunOutcome
from app.tests.job_factories import (
    BACKEND_DESCRIPTION,
    FakeJobProvider,
    aggregator_job,
    source_job,
    timeout_error,
)

FEED = "greenhouse:example"
START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@dataclass
class Clock:
    now: datetime = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def make_service(
    session_factory: sessionmaker[Session], clock: Clock
) -> Callable[..., JobIngestionService]:
    def build(*providers: FakeJobProvider) -> JobIngestionService:
        return JobIngestionService(
            session_factory, get_settings(), {provider.name: provider for provider in providers}, now=clock
        )

    return build


def _ats(**overrides: object) -> FakeJobProvider:
    return FakeJobProvider(**overrides)  # type: ignore[arg-type]


def _aggregator() -> FakeJobProvider:
    return FakeJobProvider(
        name="adzuna",
        label="Adzuna",
        kind="aggregator",
        requires_credentials=True,
        attribution="Jobs by Adzuna",
        feed_specs=[FeedSpec("adzuna:de:backend engineer", "backend", False)],
    )


def _jobs(db: Session) -> list[Job]:
    db.expire_all()
    return list(db.scalars(select(Job).order_by(Job.created_at, Job.title)))


def _run(outcomes: list[RunOutcome], db: Session) -> JobIngestionRun:
    run = db.get(JobIngestionRun, outcomes[0].run_id)
    assert run is not None
    return run


# ---------------------------------------------------------------------- persistence
def test_new_jobs_are_stored_with_listing_and_run_statistics(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    provider = _ats().queue(FEED, FeedResult(jobs=[source_job(), source_job(source_job_id="1002",
                                                                            title="Data Engineer")], invalid=1))
    outcomes = make_service(provider).run(trigger=RunTrigger.CLI)

    assert outcomes[0].status == "succeeded"
    jobs = _jobs(db)
    assert len(jobs) == 2
    job = next(job for job in jobs if job.source_job_id == "1001")
    assert job.owner_user_id is None and job.is_active and job.last_seen_at == START
    assert job.source == "greenhouse" and job.source_url == "https://boards.greenhouse.io/example/jobs/1001"
    listing = db.scalar(select(JobSourceListing).where(JobSourceListing.job_id == job.id))
    assert listing is not None and listing.match_method == "new" and listing.source_feed == FEED
    run = _run(outcomes, db)
    assert run.status == "succeeded" and run.trigger == "cli" and run.finished_at == START
    assert run.stats() == {
        "feeds_total": 1, "feeds_succeeded": 1, "fetched": 2, "created": 2, "updated": 0, "unchanged": 0,
        "linked_duplicates": 0, "invalid": 1, "deactivated": 0,
    }


def test_repeated_ingestion_is_idempotent(
    make_service: Callable[..., JobIngestionService], db: Session, clock: Clock
) -> None:
    provider = _ats().queue(FEED, FeedResult([source_job()]), FeedResult([source_job()]))
    service = make_service(provider)
    service.run()
    clock.advance(hours=6)
    outcomes = service.run()

    assert db.scalar(select(func.count()).select_from(Job)) == 1
    assert db.scalar(select(func.count()).select_from(JobSourceListing)) == 1
    assert outcomes[0].stats["unchanged"] == 1 and outcomes[0].stats["created"] == 0
    assert _jobs(db)[0].last_seen_at == clock.now


def test_changed_listings_update_the_job(make_service: Callable[..., JobIngestionService], db: Session) -> None:
    provider = _ats().queue(
        FEED, FeedResult([source_job()]), FeedResult([source_job(title="Staff Backend Engineer")])
    )
    service = make_service(provider)
    service.run()
    outcomes = service.run()

    job = _jobs(db)[0]
    assert job.title == "Staff Backend Engineer" and outcomes[0].stats["updated"] == 1


def test_duplicate_ids_within_one_response_are_stored_once(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    provider = _ats().queue(FEED, FeedResult([source_job(), source_job()]))
    make_service(provider).run()
    assert len(_jobs(db)) == 1


# ---------------------------------------------------------------------- failures
def test_provider_failure_keeps_existing_jobs(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    provider = _ats().queue(FEED, FeedResult([source_job()]), timeout_error())
    service = make_service(provider)
    service.run()
    outcomes = service.run()

    assert outcomes[0].status == "failed" and outcomes[0].retryable
    run = _run(outcomes, db)
    assert run.error_code == "timeout" and "kept" in (run.error_message or "")
    assert run.feed_errors == [{"feed": FEED, "code": "timeout", "retryable": True}]
    job = _jobs(db)[0]
    assert job.is_active  # one failed fetch never deactivates anything


def test_one_failed_feed_does_not_block_the_others(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    feeds = [FeedSpec("greenhouse:a", "A", True), FeedSpec("greenhouse:b", "B", True)]
    provider = _ats(feed_specs=feeds).queue(
        "greenhouse:a", ProviderError("not_found", "missing", retryable=False)
    ).queue("greenhouse:b", FeedResult([source_job(feed="greenhouse:b")]))

    outcomes = make_service(provider).run()

    assert outcomes[0].status == "partial" and not outcomes[0].retryable
    run = _run(outcomes, db)
    assert run.feeds_succeeded == 1 and run.error_code == "not_found"
    assert len(_jobs(db)) == 1


def test_crashing_adapter_is_contained(make_service: Callable[..., JobIngestionService], db: Session) -> None:
    provider = _ats().queue(FEED, RuntimeError("bug"))
    outcomes = make_service(provider).run()
    assert outcomes[0].status == "failed" and not outcomes[0].retryable
    assert _run(outcomes, db).error_code == "internal_error"


def test_unconfigured_and_unknown_sources_are_skipped(make_service: Callable[..., JobIngestionService]) -> None:
    outcomes = make_service(_ats(configured=False)).run(["greenhouse", "nope"])
    assert [(outcome.source, outcome.status) for outcome in outcomes] == [
        ("greenhouse", "not_configured"),
        ("nope", "not_configured"),
    ]


def test_only_one_run_per_source_at_a_time(
    make_service: Callable[..., JobIngestionService], db: Session, clock: Clock
) -> None:
    db.add(JobIngestionRun(source="greenhouse", trigger="manual", status="running", started_at=START,
                           feed_errors=[]))
    db.commit()
    provider = _ats().queue(FEED, FeedResult([source_job()]))

    assert make_service(provider).run()[0].status == "already_running"
    assert provider.calls == []

    # Once the time limit has passed, the stuck run is abandoned and a new one starts.
    clock.advance(seconds=get_settings().job_ingest_time_limit_seconds + 120)
    outcomes = make_service(provider).run()
    assert outcomes[0].status == "succeeded"
    statuses = sorted((run.status, run.error_code or "") for run in db.scalars(select(JobIngestionRun)))
    assert statuses == [("failed", "abandoned"), ("succeeded", "")]


# ---------------------------------------------------------------------- removal and expiry
def test_jobs_missing_from_a_complete_ats_feed_are_deactivated(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    provider = _ats().queue(
        FEED,
        FeedResult([source_job(), source_job(source_job_id="1002", title="Data Engineer")]),
        FeedResult([source_job()]),
    )
    service = make_service(provider)
    service.run()
    outcomes = service.run()

    jobs = {job.source_job_id: job for job in _jobs(db)}
    assert jobs["1001"].is_active
    assert not jobs["1002"].is_active and jobs["1002"].deactivated_at == START
    assert outcomes[0].stats["deactivated"] == 1
    removed = db.scalar(select(JobSourceListing).where(JobSourceListing.source_job_id == "1002"))
    assert removed is not None and removed.removed_at == START  # kept, not deleted


def test_incomplete_feed_never_deactivates(make_service: Callable[..., JobIngestionService], db: Session) -> None:
    provider = _ats().queue(
        FEED,
        FeedResult([source_job(), source_job(source_job_id="1002", title="Data Engineer")]),
        FeedResult([source_job()], complete=False),
    )
    service = make_service(provider)
    service.run()
    service.run()
    assert all(job.is_active for job in _jobs(db))


def test_suspicious_empty_feed_is_ignored(make_service: Callable[..., JobIngestionService], db: Session) -> None:
    listings = [source_job(source_job_id=str(index), title=f"Engineer {index}") for index in range(EMPTY_FEED_GUARD)]
    provider = _ats().queue(FEED, FeedResult(listings), FeedResult([]))
    service = make_service(provider)
    service.run()
    outcomes = service.run()

    assert all(job.is_active for job in _jobs(db))
    assert outcomes[0].status == "succeeded"
    assert _run(outcomes, db).feed_errors == [
        {"feed": FEED, "code": "empty_feed_ignored", "retryable": False, "warning": True}
    ]


def test_reappearing_listing_is_reactivated(make_service: Callable[..., JobIngestionService], db: Session) -> None:
    provider = _ats().queue(
        FEED,
        FeedResult([source_job(), source_job(source_job_id="1002", title="Data Engineer")]),
        FeedResult([source_job()]),
        FeedResult([source_job(), source_job(source_job_id="1002", title="Data Engineer")]),
    )
    service = make_service(provider)
    for _ in range(3):
        service.run()
    job = next(job for job in _jobs(db) if job.source_job_id == "1002")
    assert job.is_active and job.deactivated_at is None


def test_search_listings_go_stale_only_after_the_configured_days(
    make_service: Callable[..., JobIngestionService], db: Session, clock: Clock
) -> None:
    feed = "adzuna:de:backend engineer"
    other = aggregator_job(source_job_id="9", title="Platform Engineer", description_html="Different job text")
    provider = _aggregator().queue(
        feed, FeedResult([aggregator_job(), other], complete=False), FeedResult([other], complete=False),
        FeedResult([other], complete=False)
    )
    service = make_service(provider)
    service.run()
    clock.advance(days=1)
    service.run()
    assert all(job.is_active for job in _jobs(db))  # not returned for one day: still active

    clock.advance(days=get_settings().job_stale_after_days)
    service.run()
    jobs = {job.source_job_id: job for job in _jobs(db)}
    assert not jobs["4401"].is_active and jobs["9"].is_active


def test_expired_jobs_are_deactivated(
    make_service: Callable[..., JobIngestionService], db: Session, clock: Clock
) -> None:
    expiring = source_job(source_job_id="2001", title="Short Contract", expires_at=START + timedelta(days=1))
    provider = _ats().queue(FEED, FeedResult([source_job(), expiring]), FeedResult([source_job(), expiring]))
    service = make_service(provider)
    service.run()
    assert all(job.is_active for job in _jobs(db))
    clock.advance(days=2)
    service.run()
    jobs = {job.source_job_id: job for job in _jobs(db)}
    assert not jobs["2001"].is_active and jobs["1001"].is_active


# ---------------------------------------------------------------------- deduplication
def test_aggregator_snippet_is_linked_to_the_employer_posting(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    ats = _ats().queue(FEED, FeedResult([source_job()]))
    aggregator = _aggregator().queue("adzuna:de:backend engineer", FeedResult([aggregator_job()], complete=False))
    service = make_service(ats, aggregator)
    service.run()

    jobs = _jobs(db)
    assert len(jobs) == 1
    listings = list(db.scalars(select(JobSourceListing).order_by(JobSourceListing.source)))
    assert [(listing.source, listing.match_method) for listing in listings] == [
        ("adzuna", "content"), ("greenhouse", "new")
    ]
    assert jobs[0].source == "greenhouse" and not jobs[0].description_is_snippet


def test_employer_posting_replaces_an_earlier_aggregator_snippet(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    aggregator = _aggregator().queue("adzuna:de:backend engineer", FeedResult([aggregator_job()], complete=False))
    ats = _ats().queue(FEED, FeedResult([source_job()]))
    service = make_service(aggregator, ats)
    service.run()

    jobs = _jobs(db)
    assert len(jobs) == 1
    job = jobs[0]
    assert job.source == "greenhouse" and job.source_job_id == "1001"
    assert not job.description_is_snippet and "Requirements" in job.description
    assert job.application_url_kind == "employer"


def test_same_employer_url_from_two_sources_is_linked(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    lever = _ats(name="lever", feed_specs=[FeedSpec("lever:example", "Example", True)]).queue(
        "lever:example",
        FeedResult([source_job(source="lever", source_job_id="abc", feed="lever:example",
                                description_html="<p>Short text</p>",
                                source_url="https://boards.greenhouse.io/example/jobs/1001?gh_src=lever")]),
    )
    ats = _ats().queue(FEED, FeedResult([source_job()]))
    make_service(ats, lever).run()

    listing = db.scalar(select(JobSourceListing).where(JobSourceListing.source == "lever"))
    assert listing is not None and listing.match_method == "url"
    assert len(_jobs(db)) == 1


def test_same_title_at_the_same_company_in_another_city_is_a_different_job(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    aggregator = _aggregator().queue(
        "adzuna:de:backend engineer",
        FeedResult([aggregator_job(), aggregator_job(source_job_id="4402", location="Munich")], complete=False),
    )
    make_service(aggregator).run()
    assert len(_jobs(db)) == 2


def test_same_title_and_company_with_different_descriptions_are_kept_apart(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    other_text = (
        "Example Analytics is hiring a backend engineer for the payments team. You will integrate card "
        "processors, reconcile ledgers, and work closely with finance on settlement reporting and audits."
    )
    aggregator = _aggregator().queue(
        "adzuna:de:backend engineer",
        FeedResult([aggregator_job(), aggregator_job(source_job_id="4402", description_html=other_text)],
                   complete=False),
    )
    make_service(aggregator).run()
    assert len(_jobs(db)) == 2


def test_postings_in_the_same_ats_feed_are_never_merged(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    provider = _ats().queue(
        FEED,
        FeedResult([source_job(), source_job(source_job_id="1002", source_url=None, application_url=None)]),
    )
    make_service(provider).run()
    assert len(_jobs(db)) == 2  # identical text, but the employer published two postings


def test_conflicting_facts_prevent_a_merge(make_service: Callable[..., JobIngestionService], db: Session) -> None:
    aggregator = _aggregator().queue(
        "adzuna:de:backend engineer",
        FeedResult(
            [
                aggregator_job(employment_type="full_time"),
                aggregator_job(source_job_id="4402", employment_type="part_time"),
            ],
            complete=False,
        ),
    )
    make_service(aggregator).run()
    assert len(_jobs(db)) == 2


def test_secondary_source_fills_gaps_without_overwriting(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    plain = BACKEND_DESCRIPTION.replace("<p>Salary: €65,000 - €80,000 per year</p>", "")
    ats = _ats().queue(FEED, FeedResult([source_job(description_html=plain)]))
    aggregator = _aggregator().queue(
        "adzuna:de:backend engineer",
        FeedResult([aggregator_job(employment_type="full_time", title="Senior Backend Engineer")], complete=False),
    )
    make_service(ats, aggregator).run()

    job = _jobs(db)[0]
    assert job.title == "Senior Backend Engineer" and job.source == "greenhouse"
    assert (job.salary_min, job.salary_max, job.salary_currency) == (65000, 80000, "EUR")
    assert job.field_sources["salary"] == {"origin": "source", "source": "adzuna"}
    assert job.employment_type == "full_time"


def test_manual_jobs_are_never_used_as_duplicate_targets(
    make_service: Callable[..., JobIngestionService], db: Session
) -> None:
    from app.models.user import User

    user = User(full_name="Ada", email="ada@example.com", hashed_password="x")
    db.add(user)
    db.commit()
    manual = normalize_source_job(source_job(source="manual", source_job_id="m1", feed="manual"),
                                  field_origin="user")
    db.add(Job(**manual.column_values(), owner_user_id=user.id))
    db.commit()

    make_service(_ats().queue(FEED, FeedResult([source_job()]))).run()
    assert db.scalar(select(func.count()).select_from(Job).where(Job.owner_user_id.is_(None))) == 1


# ---------------------------------------------------------------------- pure dedup rules
def test_snippet_containment_and_short_text_rules() -> None:
    full = normalize_source_job(source_job()).description
    snippet = normalize_source_job(aggregator_job()).description
    assert containment(snippet, full) > 0.9
    assert descriptions_match(snippet, full)
    assert not descriptions_match("Python developer wanted", "Python developer wanted")  # too short to tell


def test_attribute_conflicts() -> None:
    stated = {"employment_type": "full_time", "workplace_type": "on-site"}
    base = normalize_source_job(source_job(**stated))
    assert not conflicting_attributes(base, normalize_source_job(source_job(source_job_id="x", **stated)))
    # Unknown values are not evidence of a different job.
    assert not conflicting_attributes(base, normalize_source_job(source_job()))
    for change in (
        {"company_name": "Other Company"},
        {"employment_type": "contract"},
        {"workplace_type": "remote"},
        {"location": "Paris, France"},
    ):
        assert conflicting_attributes(base, normalize_source_job(source_job(**{**stated, **change}))), change


# ---------------------------------------------------------------------- Celery task retries
def test_task_retries_only_the_sources_that_failed_temporarily(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import job_ingestion
    from app.workers.tasks import ingest_jobs_task

    calls: list[list[str] | None] = []

    def fake_run(sources: list[str] | None, trigger: RunTrigger, requested_by: object = None) -> list[RunOutcome]:
        calls.append(sources)
        if len(calls) == 1:
            return [RunOutcome("greenhouse", "succeeded"), RunOutcome("adzuna", "failed", retryable=True),
                    RunOutcome("jooble", "failed", retryable=False)]
        return [RunOutcome("adzuna", "succeeded")]

    monkeypatch.setattr(job_ingestion, "run_job_ingestion", fake_run)
    result = ingest_jobs_task.apply(kwargs={"sources": None, "trigger": "scheduled"})

    assert calls == [None, ["adzuna"]]
    assert result.get() == {"adzuna": "succeeded"}


def test_task_stops_retrying_after_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import job_ingestion
    from app.workers.tasks import ingest_jobs_task

    calls: list[object] = []

    def always_failing(sources: list[str] | None, trigger: RunTrigger, requested_by: object = None) -> list[RunOutcome]:
        calls.append(sources)
        return [RunOutcome("adzuna", "failed", retryable=True)]

    monkeypatch.setattr(job_ingestion, "run_job_ingestion", always_failing)
    result = ingest_jobs_task.apply(kwargs={"sources": ["adzuna"], "trigger": "manual"})

    assert len(calls) == get_settings().job_ingest_task_max_retries + 1
    assert result.get() == {"adzuna": "failed"}
