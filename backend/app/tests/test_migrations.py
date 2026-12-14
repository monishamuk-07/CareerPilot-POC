"""Migration tests.

* SQLite: runs migration 0002 on its own (0001 needs the PostgreSQL ``vector``
  extension) and checks the result matches the ORM models, then reverses it.
* PostgreSQL (integration, needs TEST_DATABASE_URL): full downgrade/upgrade
  round trip through the real migration chain.
"""

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, create_engine, inspect

from app.models import Base
from app.tests.conftest import BACKEND_DIR, alembic_config, requires_postgres

VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"


def _load_migration(filename: str) -> ModuleType:
    path: Path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def sqlite_connection() -> Iterator[Connection]:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def test_migration_chain_is_linear_and_ends_at_0002() -> None:
    script = ScriptDirectory.from_config(alembic_config())

    assert script.get_heads() == ["0002_users_auth_sessions"]
    assert script.get_revision("0002_users_auth_sessions").down_revision == "0001_enable_pgvector"


def test_0002_matches_models_and_is_reversible(sqlite_connection: Connection) -> None:
    migration = _load_migration("0002_create_users_and_auth_sessions.py")
    context = MigrationContext.configure(
        sqlite_connection, opts={"target_metadata": Base.metadata}
    )

    with Operations.context(context):
        migration.upgrade()

    inspector = inspect(sqlite_connection)
    assert {"users", "auth_sessions"} <= set(inspector.get_table_names())
    user_indexes = {ix["name"]: ix for ix in inspector.get_indexes("users")}
    assert user_indexes["ix_users_email"]["unique"] == 1
    foreign_keys = inspector.get_foreign_keys("auth_sessions")
    assert foreign_keys[0]["referred_table"] == "users"
    assert foreign_keys[0]["options"].get("ondelete") == "CASCADE"

    # No table, column, index, or nullability drift between migration and models.
    drift = [
        diff
        for diff in compare_metadata(context, Base.metadata)
        if not (isinstance(diff, list) and diff and diff[0][0] == "modify_type")
    ]
    assert drift == []

    with Operations.context(context):
        migration.downgrade()
    remaining = set(inspect(sqlite_connection).get_table_names())
    assert not ({"users", "auth_sessions"} & remaining)


@pytest.mark.integration
@requires_postgres
def test_postgres_migrations_round_trip() -> None:
    config = alembic_config()

    command.downgrade(config, "0001_enable_pgvector")
    command.upgrade(config, "head")
