"""Celery application for background jobs (resume parsing, job ingestion, embeddings).

Start a worker from the ``backend`` folder with:
    celery -A app.workers.celery_app worker --loglevel=info
"""

from celery import Celery

from app.core.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "careerpilot",
    broker=_settings.redis_url,
    backend=_settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    # One task at a time per worker process: resume processing is slow and memory-heavy.
    worker_prefetch_multiplier=1,
    # Fail fast when Redis is unreachable so an upload request is not held open.
    broker_connection_timeout=5,
    broker_transport_options={"socket_connect_timeout": 5, "socket_timeout": 10},
    redis_socket_connect_timeout=5,
)
