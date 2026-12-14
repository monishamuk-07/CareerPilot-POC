"""Shared pytest fixtures.

Environment variables are set BEFORE the application is imported, so the tests
never depend on a developer's personal .env file. Set TEST_DATABASE_URL to run
the integration tests against a real PostgreSQL database.
"""

import os

# Deterministic test configuration (must run before `app` is imported).
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-that-is-long-enough-1234"
os.environ["CORS_ORIGINS"] = "http://localhost:3000"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    # Unreachable on purpose: unit tests must not require a running database.
    "postgresql+psycopg://careerpilot:careerpilot@127.0.0.1:1/careerpilot_unreachable",
)

from collections.abc import Iterator  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Provide an HTTP test client bound to the FastAPI application."""
    with TestClient(app) as test_client:
        yield test_client
