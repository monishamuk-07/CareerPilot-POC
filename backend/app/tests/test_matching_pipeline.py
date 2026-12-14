"""Background matching against the test database with the fake embedder.

Covers embedding persistence and refresh, recalculation without duplicates,
stale matches, failures and retries, idempotency, and ownership.
"""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.tests.conftest import requires_postgres
from app.models.embedding import CandidateEmbedding, JobEmbedding
from app.models.job_match import JobMatch, MatchRun, MatchRunStatus, MatchRunTrigger
from app.models.user import User
from app.schemas.match import MatchListParams
from app.services.match_query_service import MatchQueryService
from app.services.match_runtime import MatchRuntime
from app.services.matching_service import (
    MatchRunner,
    ProfileNotReadyError,
    request_refresh,
    users_needing_refresh,
)
from app.tests.match_factories import (
    FRONTEND_DESCRIPTION,
    NURSE_DESCRIPTION,
    FakeEmbeddingProvider,
    permanent_error,
    retryable_error,
    seed_job,
    set_profile,
    user,
)


def _refresh(db: Session, runtime: MatchRuntime, account: User, *, final: bool = True) -> MatchRun:
    run, created = request_refresh(db, runtime, account, MatchRunTrigger.MANUAL)
    assert created
    MatchRunner(runtime).process(run.id, final_attempt=final)
    db.expire_all()
    return db.get(MatchRun, run.id)  # type: ignore[return-value]


def _matches(db: Session, account: User) -> list[JobMatch]:
    db.expire_all()
    return list(db.scalars(select(JobMatch).where(JobMatch.user_id == account.id).order_by(JobMatch.overall_score.desc())))


@pytest.fixture
def account(db: Session) -> User:
    person = user(db)
    set_profile(db, person)
    return person


# --------------------------------------------------------------------------- happy path and ranking
def test_refresh_scores_visible_jobs_and_ranks_the_related_one_first(
    db: Session, match_runtime: MatchRuntime, account: User
) -> None:
    backend = seed_job(db, 1)
    seed_job(db, 2, title="Frontend Developer", description_html=FRONTEND_DESCRIPTION)
    seed_job(db, 3, title="Registered Nurse", description_html=NURSE_DESCRIPTION)

    run = _refresh(db, match_runtime, account)

    assert run.status == "succeeded"
    assert (run.jobs_considered, run.jobs_embedded, run.matches_saved, run.attempts) == (3, 3, 3, 1)
    matches = _matches(db, account)
    assert matches[0].job_id == backend.id
    assert matches[0].matched_skills == ["Python", "SQL"]
    assert matches[0].missing_skills == ["Kubernetes"]
    assert all(0 <= match.overall_score <= 100 for match in matches)
    assert matches[0].details["explanation"]


def test_profile_without_content_cannot_be_matched(db: Session, match_runtime: MatchRuntime) -> None:
    person = user(db)
    seed_job(db, 1)
    with pytest.raises(ProfileNotReadyError):
        request_refresh(db, match_runtime, person, MatchRunTrigger.MANUAL)
    assert db.scalar(select(func.count()).select_from(MatchRun)) == 0


# --------------------------------------------------------------------------- embedding persistence
def test_embeddings_are_stored_and_reused_until_content_changes(
    db: Session, match_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider, account: User
) -> None:
    job = seed_job(db, 1)
    _refresh(db, match_runtime, account)
    stored = db.get(JobEmbedding, job.id)
    assert stored is not None and len(stored.embedding) == 384 and stored.model_name == fake_embedder.model_name
    candidate = db.get(CandidateEmbedding, account.id)
    assert candidate is not None and len(candidate.embedding) == 384
    calls = len(fake_embedder.calls)

    second = _refresh(db, match_runtime, account)
    assert second.jobs_embedded == 0
    assert len(fake_embedder.calls) == calls  # nothing re-embedded

    job.description = job.description + "\nYou will also mentor two junior engineers."
    db.commit()
    third = _refresh(db, match_runtime, account)
    assert third.jobs_embedded == 1
    assert len(fake_embedder.calls) == calls + 1  # the job only; the profile is unchanged

    set_profile(db, account, {"summary": {"headline": "Data engineer"}})
    _refresh(db, match_runtime, account)
    assert len(fake_embedder.calls) == calls + 2  # the profile only


def test_a_different_model_re_embeds_everything(
    db: Session, match_runtime: MatchRuntime, account: User
) -> None:
    seed_job(db, 1)
    _refresh(db, match_runtime, account)
    other = FakeEmbeddingProvider(model_name="test/another-model")
    runtime = replace(match_runtime, provider_factory=lambda: other)
    run = _refresh(db, runtime, account)
    assert run.jobs_embedded == 1
    assert db.scalar(select(JobEmbedding.model_name)) == "test/another-model"
    assert db.get(CandidateEmbedding, account.id).model_name == "test/another-model"  # type: ignore[union-attr]


# --------------------------------------------------------------------------- recalculation
def test_recalculation_updates_in_place_and_drops_unlisted_jobs(
    db: Session, match_runtime: MatchRuntime, account: User
) -> None:
    first = seed_job(db, 1)
    second = seed_job(db, 2, title="Python Developer")
    _refresh(db, match_runtime, account)
    ids = {match.job_id: match.id for match in _matches(db, account)}
    assert set(ids) == {first.id, second.id}

    second.is_active = False
    db.commit()
    run = _refresh(db, match_runtime, account)

    matches = _matches(db, account)
    assert [match.job_id for match in matches] == [first.id]
    assert matches[0].id == ids[first.id]  # same row, recalculated
    assert matches[0].run_id == run.id
    assert run.matches_removed == 1
    assert db.scalar(select(func.count()).select_from(JobMatch)) == 1


def test_expired_jobs_are_not_matched(db: Session, match_runtime: MatchRuntime, account: User) -> None:
    seed_job(db, 1, expires_at=match_runtime.now() - timedelta(days=1))
    run = _refresh(db, match_runtime, account)
    assert run.status == "succeeded" and run.matches_saved == 0


def test_candidate_pool_limits_the_jobs_scored(db: Session, match_runtime: MatchRuntime, account: User) -> None:
    for index in range(4):
        seed_job(db, index)
    runtime = replace(match_runtime, settings=get_settings().model_copy(update={"match_candidate_pool": 2}))
    run = _refresh(db, runtime, account)
    assert (run.jobs_considered, run.matches_saved) == (2, 2)


# --------------------------------------------------------------------------- ownership
def test_other_users_manual_jobs_are_never_matched(db: Session, match_runtime: MatchRuntime, account: User) -> None:
    other = user(db, "grace@example.com")
    private = seed_job(db, 1, owner=other)
    mine = seed_job(db, 2, owner=account)
    shared = seed_job(db, 3)
    _refresh(db, match_runtime, account)
    assert {match.job_id for match in _matches(db, account)} == {mine.id, shared.id}
    assert private.id not in {match.job_id for match in _matches(db, account)}


# --------------------------------------------------------------------------- staleness
def test_matches_become_stale_when_inputs_change(
    db: Session, match_runtime: MatchRuntime, account: User
) -> None:
    job = seed_job(db, 1)
    _refresh(db, match_runtime, account)

    def reasons(runtime: MatchRuntime = match_runtime) -> list[str]:
        db.expire_all()
        return MatchQueryService(db, runtime).summary(account).stale_reasons

    assert reasons() == []
    set_profile(db, account, {"summary": {"headline": "Platform engineer"}})
    assert reasons() == ["profile_changed"]

    _refresh(db, match_runtime, account)
    assert reasons() == []
    job.required_skills = ["Python", "PostgreSQL", "Rust"]
    db.commit()
    assert reasons() == ["job_changed"]

    _refresh(db, match_runtime, account)
    weights = get_settings().model_copy(update={"match_weight_semantic": 0.5, "match_weight_skills": 0.4})
    assert reasons(replace(match_runtime, settings=weights)) == ["scoring_changed"]
    other_model = replace(match_runtime, provider_factory=lambda: FakeEmbeddingProvider("test/other"))
    assert reasons(other_model) == ["model_changed"]

    listed = MatchQueryService(db, match_runtime).list(account, MatchListParams()).items
    assert listed[0].is_stale is False


# --------------------------------------------------------------------------- failures
def test_retryable_embedding_failure_requeues_and_keeps_existing_matches(
    db: Session, match_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider, account: User
) -> None:
    seed_job(db, 1)
    _refresh(db, match_runtime, account)
    before = [(match.id, match.overall_score) for match in _matches(db, account)]
    seed_job(db, 2, title="Python Developer")  # needs an embedding, which will fail

    fake_embedder.fail_next(retryable_error())
    run = _refresh(db, match_runtime, account, final=False)
    assert (run.status, run.error_code, run.finished_at) == ("queued", "embedding_model_unavailable", None)
    assert [(match.id, match.overall_score) for match in _matches(db, account)] == before

    MatchRunner(match_runtime).process(run.id, final_attempt=True)  # the retry succeeds
    db.expire_all()
    run = db.get(MatchRun, run.id)
    assert run is not None
    assert (run.status, run.attempts, run.error_code) == ("succeeded", 2, None)
    assert len(_matches(db, account)) == 2


def test_final_or_permanent_failures_mark_the_run_failed(
    db: Session, match_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider, account: User
) -> None:
    seed_job(db, 1)
    fake_embedder.fail_next(retryable_error())
    run = _refresh(db, match_runtime, account, final=True)
    assert (run.status, run.error_code) == ("failed", "embedding_model_unavailable")
    assert run.finished_at is not None

    fake_embedder.fail_next(permanent_error())
    run = _refresh(db, match_runtime, account, final=False)  # not retried: the library is missing
    assert (run.status, run.error_code) == ("failed", "embeddings_not_installed")
    assert _matches(db, account) == []


def test_unexpected_errors_are_recorded_not_swallowed(
    db: Session, match_runtime: MatchRuntime, account: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import matching_service

    seed_job(db, 1)
    run, _ = request_refresh(db, match_runtime, account, MatchRunTrigger.MANUAL)

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(matching_service, "nearest_jobs", explode)
    with pytest.raises(RuntimeError):
        MatchRunner(match_runtime).process(run.id)
    db.expire_all()
    failed = db.get(MatchRun, run.id)
    assert failed is not None and (failed.status, failed.error_code) == ("failed", "internal_error")


# --------------------------------------------------------------------------- idempotency
def test_processing_is_idempotent_and_refresh_requests_are_deduplicated(
    db: Session, match_runtime: MatchRuntime, account: User
) -> None:
    seed_job(db, 1)
    run, created = request_refresh(db, match_runtime, account, MatchRunTrigger.MANUAL)
    again, created_again = request_refresh(db, match_runtime, account, MatchRunTrigger.MANUAL)
    assert created and not created_again and again.id == run.id

    assert MatchRunner(match_runtime).process(run.id).status == "succeeded"
    assert MatchRunner(match_runtime).process(run.id).status == "skipped"  # duplicate delivery
    assert db.scalar(select(func.count()).select_from(JobMatch)) == 1


def test_an_abandoned_run_is_replaced(db: Session, match_runtime: MatchRuntime, account: User) -> None:
    stuck = MatchRun(user_id=account.id, status=MatchRunStatus.RUNNING.value, trigger="manual",
                     started_at=match_runtime.now() - timedelta(days=1))
    db.add(stuck)
    db.commit()
    run, created = request_refresh(db, match_runtime, account, MatchRunTrigger.MANUAL)
    assert created and run.id != stuck.id
    db.refresh(stuck)
    assert (stuck.status, stuck.error_code) == ("failed", "abandoned")


# --------------------------------------------------------------------------- Celery tasks
@pytest.fixture
def task_runtime(match_runtime: MatchRuntime, monkeypatch: pytest.MonkeyPatch) -> MatchRuntime:
    from app.services import match_runtime as runtime_module

    monkeypatch.setattr(runtime_module, "get_match_runtime", lambda: match_runtime)
    return match_runtime


def test_celery_task_retries_a_temporary_failure_then_succeeds(
    db: Session, task_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider, account: User
) -> None:
    from app.workers.tasks import refresh_matches_task

    seed_job(db, 1)
    run, _ = request_refresh(db, task_runtime, account, MatchRunTrigger.MANUAL)
    fake_embedder.fail_next(retryable_error())

    result = refresh_matches_task.apply(kwargs={"run_id": str(run.id)})

    assert result.get() == "succeeded"
    db.expire_all()
    stored = db.get(MatchRun, run.id)
    assert stored is not None and (stored.status, stored.attempts) == ("succeeded", 2)


def test_celery_task_gives_up_after_the_retry_limit(
    db: Session, task_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider, account: User
) -> None:
    from app.workers.tasks import refresh_matches_task

    seed_job(db, 1)
    run, _ = request_refresh(db, task_runtime, account, MatchRunTrigger.MANUAL)
    attempts = get_settings().match_task_max_retries + 1
    fake_embedder.fail_next(*(retryable_error() for _ in range(attempts + 2)))

    result = refresh_matches_task.apply(kwargs={"run_id": str(run.id)})

    assert result.get() == "failed"
    db.expire_all()
    stored = db.get(MatchRun, run.id)
    assert stored is not None and (stored.status, stored.attempts) == ("failed", attempts)


def test_celery_task_is_idempotent(db: Session, task_runtime: MatchRuntime, account: User) -> None:
    from app.workers.tasks import refresh_matches_task

    seed_job(db, 1)
    run, _ = request_refresh(db, task_runtime, account, MatchRunTrigger.MANUAL)
    assert refresh_matches_task.apply(kwargs={"run_id": str(run.id)}).get() == "succeeded"
    assert refresh_matches_task.apply(kwargs={"run_id": str(run.id)}).get() == "skipped"
    assert refresh_matches_task.apply(kwargs={"run_id": "not-a-uuid"}).get() == "invalid"
    assert db.scalar(select(func.count()).select_from(JobMatch)) == 1


def test_embed_jobs_task_embeds_listed_jobs_once(
    db: Session, task_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider
) -> None:
    from app.workers.tasks import embed_jobs_task

    seed_job(db, 1)
    hidden = seed_job(db, 2)
    hidden.is_active = False  # not listed: skipped
    db.commit()
    assert embed_jobs_task.apply().get() == {"checked": 1, "embedded": 1}
    assert embed_jobs_task.apply().get() == {"checked": 1, "embedded": 0}


def test_scheduled_refresh_queues_users_whose_matches_went_stale(
    db: Session, task_runtime: MatchRuntime, account: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.workers import tasks

    seed_job(db, 1)
    _refresh(db, task_runtime, account)
    never = user(db, "grace@example.com")
    set_profile(db, never)  # has a profile but never asked for matches: left alone
    assert users_needing_refresh(db, 10) == []

    # A job is added and embedded after the last successful refresh finished.
    last = db.scalar(select(MatchRun).where(MatchRun.user_id == account.id))
    assert last is not None
    last.finished_at = task_runtime.now() - timedelta(hours=1)
    db.commit()
    seed_job(db, 2, title="Python Developer")
    tasks.embed_jobs_task.apply()

    queued: list[dict[str, str]] = []
    monkeypatch.setattr(tasks.refresh_matches_task, "apply_async", lambda kwargs, retry: queued.append(kwargs))
    assert users_needing_refresh(db, 10) == [account.id]
    assert tasks.refresh_stale_matches_task.apply().get() == 1
    assert len(queued) == 1


def test_ingestion_queues_job_embedding_when_jobs_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.job_ingestion import RunOutcome
    from app.workers import tasks

    queued: list[bool] = []
    monkeypatch.setattr(tasks.embed_jobs_task, "apply_async", lambda retry: queued.append(retry))
    monkeypatch.setattr(tasks, "_settings", get_settings().model_copy(update={"embedding_provider": "sentence_transformers"}))

    tasks._queue_job_embeddings([RunOutcome("greenhouse", "succeeded", stats={"created": 0, "updated": 0})])
    assert queued == []
    tasks._queue_job_embeddings([RunOutcome("greenhouse", "succeeded", stats={"created": 2})])
    assert queued == [False]


# --------------------------------------------------------------------------- PostgreSQL only
@pytest.mark.integration
@requires_postgres
def test_pgvector_search_orders_by_cosine_similarity(
    db: Session, match_runtime: MatchRuntime, fake_embedder: FakeEmbeddingProvider, account: User
) -> None:
    """The pgvector query (``<=>``) must agree with the exact Python computation."""
    from app.rag.embeddings import cosine
    from app.rag.vector_search import nearest_jobs
    from app.services.job_service import JobService

    assert db.get_bind().dialect.name == "postgresql"
    seed_job(db, 1)
    seed_job(db, 2, title="Frontend Developer", description_html=FRONTEND_DESCRIPTION)
    seed_job(db, 3, title="Registered Nurse", description_html=NURSE_DESCRIPTION)
    _refresh(db, match_runtime, account)

    profile_vector = db.get(CandidateEmbedding, account.id).embedding  # type: ignore[union-attr]
    jobs = JobService(db, now=match_runtime.now())
    found = nearest_jobs(
        db, profile_vector, conditions=[jobs.visible_condition(account), jobs.listed_condition()],
        model_name=fake_embedder.model_name, limit=2,
    )
    expected = sorted(
        ((row.job_id, cosine(profile_vector, row.embedding)) for row in db.scalars(select(JobEmbedding))),
        key=lambda item: -item[1],
    )[:2]
    assert [item.job_id for item in found] == [job_id for job_id, _ in expected]
