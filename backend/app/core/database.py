"""Database engine and session management (SQLAlchemy 2.0).

The engine is created lazily, so importing the application does not require a
running PostgreSQL server. Connections are only opened when a query runs.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """Return the process-wide SQLAlchemy engine."""
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,  # detect dropped connections before using them
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    """Return the session factory bound to the shared engine."""
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency that yields a database session and always closes it."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
