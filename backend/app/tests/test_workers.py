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


def test_ats_task_failures_never_log_exception_messages(monkeypatch, caplog) -> None:  # type: ignore[no-untyped-def]
    """Exception messages can contain resume or job text; only the type and location are logged."""
    import logging

    from app.services import ats_runner, ats_runtime

    class ExplodingRunner:
        def __init__(self, _runtime: object) -> None:
            pass

        def process(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("Senior engineer at Secret Corp, jane@example.com")

    monkeypatch.setattr(ats_runner, "AtsRunner", ExplodingRunner)
    monkeypatch.setattr(ats_runtime, "get_ats_runtime", lambda: None)
    task = celery_app.tasks["careerpilot.ats.analyze"]
    with caplog.at_level(logging.DEBUG):
        result = task.apply(kwargs={"analysis_id": "00000000-0000-0000-0000-000000000001"})
    assert result.successful() and result.result == "failed"
    assert "error=ValueError" in caplog.text
    assert "Secret Corp" not in caplog.text and "jane@example.com" not in caplog.text


def test_copilot_task_is_registered_with_limits_and_retries() -> None:
    task = celery_app.tasks["careerpilot.copilot.generate"]
    assert task.acks_late and task.reject_on_worker_lost and task.max_retries >= 0
    assert task.soft_time_limit and task.time_limit > task.soft_time_limit


def test_copilot_task_rejects_an_invalid_id() -> None:
    task = celery_app.tasks["careerpilot.copilot.generate"]
    result = task.apply(kwargs={"document_id": "not-a-uuid"})
    assert result.successful() and result.result == "invalid"


def test_copilot_task_failures_never_log_exception_messages(monkeypatch, caplog) -> None:  # type: ignore[no-untyped-def]
    """Exception messages can contain profile, job or draft text; only the type and location are logged."""
    import logging

    from app.services import copilot_runner, copilot_runtime

    class ExplodingRunner:
        def __init__(self, _runtime: object) -> None:
            pass

        def process(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("Dear Jordan, I led ML at Secret Corp. priya@example.com")

    monkeypatch.setattr(copilot_runner, "CopilotRunner", ExplodingRunner)
    monkeypatch.setattr(copilot_runtime, "get_copilot_runtime", lambda: None)
    task = celery_app.tasks["careerpilot.copilot.generate"]
    with caplog.at_level(logging.DEBUG):
        result = task.apply(kwargs={"document_id": "00000000-0000-0000-0000-000000000001"})
    assert result.successful() and result.result == "failed"
    assert "error=ValueError" in caplog.text
    assert "Secret Corp" not in caplog.text and "priya@example.com" not in caplog.text
