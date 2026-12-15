"""Shared pytest fixtures.

Environment variables are set BEFORE the application is imported, so the tests
never depend on a developer's personal .env file.

Database strategy
-----------------
* Default: API tests run against an in-memory SQLite database created from the
  ORM metadata. Fast, needs no services, but it is NOT PostgreSQL.
* ``TEST_DATABASE_URL`` set: the same API tests run against that PostgreSQL
  database, whose schema is built by the real Alembic migrations, and the
  ``integration`` tests are enabled. Use a dedicated, disposable database:
  rows are deleted after every test and the migration test drops tables.
"""

import os
import tempfile

# Deterministic test configuration (must run before `app` is imported).
os.environ["APP_ENV"] = "test"
# Resume files go to a throw-away directory; processing runs inline; no real LLM is ever called.
os.environ["RESUME_STORAGE_DIR"] = tempfile.mkdtemp(prefix="careerpilot-test-storage-")
os.environ["RESUME_PROCESSING_MODE"] = "inline"
os.environ["LLM_PROVIDER"] = "disabled"
# Job discovery: no provider is configured from a developer's .env; tests inject fake providers.
# Ingestion triggered through the API runs inline; no network call is ever made.
for _name in ("GREENHOUSE_BOARDS", "LEVER_SITES", "ADZUNA_APP_ID", "ADZUNA_APP_KEY", "ADZUNA_KEYWORDS",
              "JOOBLE_API_KEY", "JOOBLE_KEYWORDS"):
    os.environ[_name] = ""
os.environ["JOB_INGESTION_MODE"] = "inline"
os.environ["JOB_PROVIDER_MIN_INTERVAL_SECONDS"] = "0"
# Job matching: never load a real embedding model; tests inject a deterministic fake.
# Refreshes requested through the API run inline. Default weights, whatever a developer's .env says.
os.environ["EMBEDDING_PROVIDER"] = "disabled"
os.environ["MATCH_PROCESSING_MODE"] = "inline"
os.environ["MATCH_AUTO_REFRESH_INTERVAL_MINUTES"] = "0"
for _name, _value in (("MATCH_WEIGHT_SEMANTIC", "0.6"), ("MATCH_WEIGHT_SKILLS", "0.3"),
                      ("MATCH_WEIGHT_EXPERIENCE", "0.1"), ("MATCH_UNKNOWN_COMPONENT_SCORE", "50"),
                      ("MATCH_SEMANTIC_FLOOR", "0.25"), ("MATCH_SEMANTIC_CEILING", "0.90"),
                      ("MATCH_CANDIDATE_POOL", "300")):
    os.environ[_name] = _value
# ATS analyzer: analyses requested through the API run inline; default weights and limits; AI steps
# are enabled but only ever reach the fake LLM a test installs (LLM_PROVIDER stays disabled).
os.environ["ATS_PROCESSING_MODE"] = "inline"
os.environ["COPILOT_PROCESSING_MODE"] = "inline"
for _name, _value in (("ATS_WEIGHT_KEYWORDS", "0.30"), ("ATS_WEIGHT_SKILLS", "0.25"),
                      ("ATS_WEIGHT_EXPERIENCE", "0.20"), ("ATS_WEIGHT_RELEVANCE", "0.15"),
                      ("ATS_WEIGHT_STRUCTURE", "0.10"), ("ATS_UNKNOWN_COMPONENT_SCORE", "50"),
                      ("ATS_JD_MIN_CHARS", "150"), ("ATS_JD_MAX_CHARS", "30000"), ("ATS_AI_JD_ENRICHMENT", "true"),
                      ("ATS_AI_SUGGESTIONS", "true"), ("ATS_MAX_ACTIVE_PER_USER", "3")):
    os.environ[_name] = _value
os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-that-is-long-enough-1234"
os.environ["CORS_ORIGINS"] = "http://localhost:3000"
os.environ["COOKIE_SECURE"] = "false"  # TestClient talks plain HTTP
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    # Unreachable on purpose: nothing may silently use a developer database.
    "postgresql+psycopg://careerpilot:careerpilot@127.0.0.1:1/careerpilot_unreachable",
)

from collections.abc import Callable, Iterator  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import Engine, create_engine, event  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.job_sources.base import JobProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.services.ats_runtime import AtsRuntime, get_ats_runtime  # noqa: E402
from app.services.copilot_runtime import CopilotRuntime, get_copilot_runtime  # noqa: E402
from app.services.job_runtime import JobRuntime, get_job_runtime  # noqa: E402
from app.services.match_runtime import MatchRuntime, get_match_runtime  # noqa: E402
from app.services.resume_runtime import ResumeRuntime, get_resume_runtime  # noqa: E402
from app.storage import LocalFileStorage  # noqa: E402
from app.tests.fakes import FakeLLMProvider, LLMSwitch  # noqa: E402
from app.tests.match_factories import FakeEmbeddingProvider  # noqa: E402

TEST_DATABASE_URL: str | None = os.environ.get("TEST_DATABASE_URL")
USING_POSTGRES = bool(TEST_DATABASE_URL)
BACKEND_DIR = Path(__file__).resolve().parents[2]

requires_postgres = pytest.mark.skipif(
    not USING_POSTGRES, reason="Set TEST_DATABASE_URL to run PostgreSQL integration tests"
)


def alembic_config() -> Config:
    """Alembic configuration pointing at this repository's migrations."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    """One engine per test run, with the full schema in place."""
    if USING_POSTGRES:
        assert TEST_DATABASE_URL is not None
        command.upgrade(alembic_config(), "head")
        engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    else:
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,  # one shared connection keeps the in-memory DB alive
        )
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(db_engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Session factory for one test; every table is emptied afterwards."""
    factory = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    yield factory
    with db_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """A session for arranging and inspecting data directly in tests."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def fake_llm() -> FakeLLMProvider:
    """Scripted LLM provider: tests queue the answers it should give."""
    return FakeLLMProvider()


@pytest.fixture
def resume_storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path / "resumes")


@pytest.fixture
def resume_runtime(
    session_factory: sessionmaker[Session], resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> ResumeRuntime:
    """Runtime with per-test storage, the test database, the fake LLM, and no backoff sleeps."""
    return ResumeRuntime(
        settings=get_settings(),
        storage=resume_storage,
        session_factory=session_factory,
        llm_provider_factory=lambda: fake_llm,
        sleep=lambda _seconds: None,
    )


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> Iterator[None]:
    rate_limiter.reset()
    yield
    rate_limiter.reset()


@pytest.fixture
def job_providers() -> dict[str, JobProvider]:
    """Providers the API and ingestion use in a test. Empty unless a test adds fakes."""
    return {}


@pytest.fixture
def job_runtime(session_factory: sessionmaker[Session], job_providers: dict[str, JobProvider]) -> JobRuntime:
    return JobRuntime(
        settings=get_settings(), session_factory=session_factory, providers_factory=lambda: job_providers
    )


@pytest.fixture
def fake_embedder() -> FakeEmbeddingProvider:
    """Deterministic embedding provider (no model, no network)."""
    return FakeEmbeddingProvider()


@pytest.fixture
def match_runtime(session_factory: sessionmaker[Session], fake_embedder: FakeEmbeddingProvider) -> MatchRuntime:
    return MatchRuntime(settings=get_settings(), session_factory=session_factory, provider_factory=lambda: fake_embedder)


@pytest.fixture
def ats_llm() -> LLMSwitch:
    """The LLM the ATS analyzer sees: none (AI off) unless a test installs a fake provider."""
    return LLMSwitch()


@pytest.fixture
def ats_runtime(session_factory: sessionmaker[Session], ats_llm: LLMSwitch) -> AtsRuntime:
    return AtsRuntime(
        settings=get_settings(),
        session_factory=session_factory,
        llm_provider_factory=lambda: ats_llm.provider,
        sleep=lambda _seconds: None,
    )


@pytest.fixture
def copilot_llm() -> LLMSwitch:
    """The LLM the application copilot sees: none (AI off) unless a test installs a fake provider."""
    return LLMSwitch()


@pytest.fixture
def copilot_runtime(session_factory: sessionmaker[Session], copilot_llm: LLMSwitch) -> CopilotRuntime:
    return CopilotRuntime(
        settings=get_settings(),
        session_factory=session_factory,
        llm_provider_factory=lambda: copilot_llm.provider,
        sleep=lambda _seconds: None,
    )


@pytest.fixture
def make_client(
    session_factory: sessionmaker[Session],
    resume_runtime: ResumeRuntime,
    job_runtime: JobRuntime,
    match_runtime: MatchRuntime,
    ats_runtime: AtsRuntime,
    copilot_runtime: CopilotRuntime,
) -> Iterator[Callable[[], TestClient]]:
    """Build independent HTTP clients (separate cookie jars = separate browsers)."""

    def _get_test_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _get_test_db
    app.dependency_overrides[get_resume_runtime] = lambda: resume_runtime
    app.dependency_overrides[get_job_runtime] = lambda: job_runtime
    app.dependency_overrides[get_match_runtime] = lambda: match_runtime
    app.dependency_overrides[get_ats_runtime] = lambda: ats_runtime
    app.dependency_overrides[get_copilot_runtime] = lambda: copilot_runtime
    clients: list[TestClient] = []

    def _factory() -> TestClient:
        test_client = TestClient(app)
        test_client.__enter__()
        clients.append(test_client)
        return test_client

    yield _factory
    for test_client in clients:
        test_client.__exit__(None, None, None)
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_resume_runtime, None)
    app.dependency_overrides.pop(get_job_runtime, None)
    app.dependency_overrides.pop(get_match_runtime, None)
    app.dependency_overrides.pop(get_ats_runtime, None)
    app.dependency_overrides.pop(get_copilot_runtime, None)


@pytest.fixture
def client(make_client: Callable[[], TestClient]) -> TestClient:
    """Provide an HTTP test client bound to the FastAPI application."""
    return make_client()
