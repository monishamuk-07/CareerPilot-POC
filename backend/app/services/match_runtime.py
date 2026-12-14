"""Collaborators for job matching, bundled so tests can replace them in one place."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.matching.scoring import MatchingConfig
from app.rag.embeddings import EmbeddingProvider, get_embedding_provider


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class MatchRuntime:
    settings: Settings
    session_factory: sessionmaker[Session]
    provider_factory: Callable[[], EmbeddingProvider]
    now: Callable[[], datetime] = field(default=_utcnow)

    def provider(self) -> EmbeddingProvider:
        return self.provider_factory()

    @property
    def config(self) -> MatchingConfig:
        return MatchingConfig.from_settings(self.settings)


@lru_cache
def get_match_runtime() -> MatchRuntime:
    return MatchRuntime(
        settings=get_settings(),
        session_factory=get_session_factory(),
        provider_factory=get_embedding_provider,
    )
