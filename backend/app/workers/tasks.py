"""Background task definitions. Real pipelines are added in later phases."""

from app.workers.celery_app import celery_app


@celery_app.task(name="careerpilot.ping")
def ping() -> str:
    """Round-trip task used to confirm the worker can consume jobs."""
    return "pong"
