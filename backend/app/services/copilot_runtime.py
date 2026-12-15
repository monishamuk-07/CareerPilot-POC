"""Collaborators for the application copilot, bundled so tests can replace them in one place."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.llm.base import LLMProvider
from app.llm.factory import get_llm_provider


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class CopilotRuntime:
    settings: Settings
    session_factory: sessionmaker[Session]
    llm_provider_factory: Callable[[], LLMProvider | None]
    now: Callable[[], datetime] = field(default=_utcnow)
    sleep: Callable[[float], None] = field(default=time.sleep)

    def llm_provider(self) -> LLMProvider | None:
        return self.llm_provider_factory()


@lru_cache
def get_copilot_runtime() -> CopilotRuntime:
    return CopilotRuntime(
        settings=get_settings(),
        session_factory=get_session_factory(),
        llm_provider_factory=get_llm_provider,
    )
