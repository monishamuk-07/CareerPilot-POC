"""Collaborators for job discovery, bundled so tests can replace them in one place."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.job_sources.base import JobProvider
from app.job_sources.registry import build_providers


@dataclass
class JobRuntime:
    settings: Settings
    session_factory: sessionmaker[Session]
    providers_factory: Callable[[], dict[str, JobProvider]]

    def providers(self) -> dict[str, JobProvider]:
        return self.providers_factory()


@lru_cache
def get_job_runtime() -> JobRuntime:
    settings = get_settings()
    return JobRuntime(
        settings=settings,
        session_factory=get_session_factory(),
        providers_factory=lambda: build_providers(settings),
    )
