"""Tests for the Celery application wiring (no broker required)."""

from app.workers.celery_app import celery_app
from app.workers.tasks import ping


def test_ping_task_is_registered_under_stable_name() -> None:
    assert "careerpilot.ping" in celery_app.tasks


def test_ping_task_returns_pong() -> None:
    assert ping() == "pong"


def test_celery_uses_json_serialization() -> None:
    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.accept_content == ["json"]


def test_resume_task_is_registered_with_time_limits() -> None:
    task = celery_app.tasks["careerpilot.resumes.process"]
    assert task.acks_late is True
    assert task.soft_time_limit is not None and task.time_limit > task.soft_time_limit


def test_job_ingestion_task_is_registered_and_scheduled() -> None:
    task = celery_app.tasks["careerpilot.jobs.ingest"]
    assert task.acks_late and task.max_retries >= 0
    assert task.soft_time_limit and task.time_limit and task.time_limit > task.soft_time_limit
    schedule = celery_app.conf.beat_schedule["ingest-jobs"]
    assert schedule["task"] == "careerpilot.jobs.ingest"
    assert schedule["kwargs"] == {"trigger": "scheduled"}


def test_matching_tasks_are_registered_with_limits_and_retries() -> None:
    refresh = celery_app.tasks["careerpilot.matches.refresh"]
    assert refresh.acks_late and refresh.max_retries >= 0
    assert refresh.soft_time_limit and refresh.time_limit > refresh.soft_time_limit
    assert "careerpilot.matches.embed_jobs" in celery_app.tasks
    assert "careerpilot.matches.refresh_stale" in celery_app.tasks
    # The periodic stale-match refresh is off unless MATCH_AUTO_REFRESH_INTERVAL_MINUTES is set.
    assert "refresh-stale-matches" not in celery_app.conf.beat_schedule


def test_ats_task_is_registered_with_limits_and_retries() -> None:
    task = celery_app.tasks["careerpilot.ats.analyze"]
    assert task.acks_late and task.reject_on_worker_lost and task.max_retries >= 0
    assert task.soft_time_limit and task.time_limit > task.soft_time_limit
