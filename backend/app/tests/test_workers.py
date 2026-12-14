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
