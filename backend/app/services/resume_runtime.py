"""Everything the resume pipeline needs from the outside world, in one object.

The API passes it to inline background processing; the Celery worker builds
its own. Tests replace it with temporary storage and a fake LLM provider.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.llm import LLMProvider, get_llm_provider
from app.storage import FileStorage, get_resume_storage


@dataclass(frozen=True)
class ResumeRuntime:
    settings: Settings
    storage: FileStorage
    session_factory: sessionmaker[Session]
    llm_provider_factory: Callable[[], LLMProvider | None]
    sleep: Callable[[float], None] = field(default=time.sleep)

    @property
    def stale_after_seconds(self) -> int:
        """A ``processing`` resume silent for this long is treated as abandoned."""
        return self.settings.resume_task_time_limit_seconds + 60


@lru_cache
def get_resume_runtime() -> ResumeRuntime:
    """Default runtime for this process (FastAPI dependency and Celery worker)."""
    return ResumeRuntime(
        settings=get_settings(),
        storage=get_resume_storage(),
        session_factory=get_session_factory(),
        llm_provider_factory=get_llm_provider,
    )
