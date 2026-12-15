"""Migration tests.

* SQLite: runs migrations 0002 to 0007 (0001 needs the PostgreSQL ``vector``
  extension), checks the result matches the ORM models, then reverses them.
* PostgreSQL (integration, needs TEST_DATABASE_URL): full downgrade/upgrade
  round trips through the real migration chain.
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
PHASE2_TABLES = {"users", "auth_sessions"}
PHASE3_TABLES = {"resumes", "resume_extractions", "candidate_profiles"}
PHASE4_TABLES = {"jobs", "job_source_listings", "job_ingestion_runs"}
PHASE5_TABLES = {"job_embeddings", "candidate_embeddings", "match_runs", "job_matches"}
PHASE6_TABLES = {
    "ats_analyses",
    "ats_score_components",
    "ats_keyword_results",
    "ats_structure_checks",
    "ats_recommendations",
}
PHASE7_TABLES = {"applications", "application_status_events", "application_documents"}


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


def _drift(context: MigrationContext) -> list[object]:
    """Differences between the migrated schema and the models, ignoring SQLite type aliasing."""
    return [
        diff
        for diff in compare_metadata(context, Base.metadata)
        if not (isinstance(diff, list) and diff and diff[0][0] == "modify_type")
    ]


def test_migration_chain_is_linear_and_ends_at_0007() -> None:
    script = ScriptDirectory.from_config(alembic_config())

    assert script.get_heads() == ["0007_application_copilot"]
    assert script.get_revision("0007_application_copilot").down_revision == "0006_ats_analyzer"
    assert script.get_revision("0006_ats_analyzer").down_revision == "0005_job_matching"
    assert script.get_revision("0005_job_matching").down_revision == "0004_job_discovery"
    assert script.get_revision("0004_job_discovery").down_revision == "0003_resume_intelligence"
    assert script.get_revision("0003_resume_intelligence").down_revision == "0002_users_auth_sessions"
    assert script.get_revision("0002_users_auth_sessions").down_revision == "0001_enable_pgvector"


def test_migrations_match_models_and_are_reversible(sqlite_connection: Connection) -> None:
    phase2 = _load_migration("0002_create_users_and_auth_sessions.py")
    phase3 = _load_migration("0003_create_resume_intelligence_tables.py")
    phase4 = _load_migration("0004_create_job_discovery_tables.py")
    phase5 = _load_migration("0005_create_job_matching_tables.py")
    phase6 = _load_migration("0006_create_ats_analysis_tables.py")
    phase7 = _load_migration("0007_create_application_copilot_tables.py")
    context = MigrationContext.configure(sqlite_connection, opts={"target_metadata": Base.metadata})

    with Operations.context(context):
        phase2.upgrade()
        phase3.upgrade()
        phase4.upgrade()
        phase5.upgrade()
        phase6.upgrade()
        phase7.upgrade()

    inspector = inspect(sqlite_connection)
    assert PHASE2_TABLES | PHASE3_TABLES | PHASE4_TABLES | PHASE5_TABLES | PHASE6_TABLES | PHASE7_TABLES <= set(
        inspector.get_table_names()
    )
    user_indexes = {ix["name"]: ix for ix in inspector.get_indexes("users")}
    assert user_indexes["ix_users_email"]["unique"] == 1
    session_fk = inspector.get_foreign_keys("auth_sessions")[0]
    assert session_fk["referred_table"] == "users"
    assert session_fk["options"].get("ondelete") == "CASCADE"

    resume_indexes = {ix["name"] for ix in inspector.get_indexes("resumes")}
    assert {"ix_resumes_user_id_created_at", "ix_resumes_user_id_processing_status"} <= resume_indexes
    owner_fk = next(
        fk for fk in inspector.get_foreign_keys("resume_extractions") if fk["referred_table"] == "resumes"
    )
    assert owner_fk["constrained_columns"] == ["resume_id", "user_id"]
    assert owner_fk["options"].get("ondelete") == "CASCADE"
    source_fk = next(
        fk for fk in inspector.get_foreign_keys("candidate_profiles") if fk["referred_table"] == "resumes"
    )
    assert source_fk["options"].get("ondelete") == "SET NULL"
    unique = {tuple(uc["column_names"]) for uc in inspector.get_unique_constraints("resume_extractions")}
    assert ("resume_id",) in unique

    job_unique = {tuple(uc["column_names"]) for uc in inspector.get_unique_constraints("jobs")}
    assert ("source", "source_job_id") in job_unique
    listing_unique = {tuple(uc["column_names"]) for uc in inspector.get_unique_constraints("job_source_listings")}
    assert ("source", "source_job_id") in listing_unique
    run_indexes = {ix["name"]: ix for ix in inspector.get_indexes("job_ingestion_runs")}
    assert run_indexes["uq_job_ingestion_runs_one_running"]["unique"] == 1
    assert "is_admin" in {column["name"] for column in inspector.get_columns("users")}

    match_unique = {tuple(uc["column_names"]) for uc in inspector.get_unique_constraints("job_matches")}
    assert ("user_id", "job_id") in match_unique
    match_run_indexes = {ix["name"]: ix for ix in inspector.get_indexes("match_runs")}
    assert match_run_indexes["uq_match_runs_one_active"]["unique"] == 1
    match_fks = {fk["referred_table"]: fk["options"].get("ondelete") for fk in inspector.get_foreign_keys("job_matches")}
    assert match_fks == {"users": "CASCADE", "jobs": "CASCADE", "match_runs": "SET NULL"}
    embedding_fk = inspector.get_foreign_keys("job_embeddings")[0]
    assert (embedding_fk["referred_table"], embedding_fk["options"].get("ondelete")) == ("jobs", "CASCADE")

    ats_indexes = {ix["name"]: ix for ix in inspector.get_indexes("ats_analyses")}
    assert ats_indexes["uq_ats_analyses_one_active"]["unique"] == 1
    assert {"ix_ats_analyses_user_id_created_at", "ix_ats_analyses_user_id_resume_id"} <= set(ats_indexes)
    ats_fks = {fk["referred_table"]: fk for fk in inspector.get_foreign_keys("ats_analyses")}
    assert ats_fks["resumes"]["constrained_columns"] == ["resume_id", "user_id"]
    assert ats_fks["resumes"]["options"].get("ondelete") == "CASCADE"
    assert ats_fks["jobs"]["options"].get("ondelete") == "SET NULL"
    assert ats_fks["users"]["options"].get("ondelete") == "CASCADE"
    for child in PHASE6_TABLES - {"ats_analyses"}:
        child_fk = inspector.get_foreign_keys(child)[0]
        assert (child_fk["referred_table"], child_fk["options"].get("ondelete")) == ("ats_analyses", "CASCADE")
    keyword_unique = {tuple(uc["column_names"]) for uc in inspector.get_unique_constraints("ats_keyword_results")}
    assert ("analysis_id", "keyword_key") in keyword_unique

    application_indexes = {ix["name"]: ix for ix in inspector.get_indexes("applications")}
    assert application_indexes["uq_applications_user_job"]["unique"] == 1
    assert {"ix_applications_user_id_status", "ix_applications_user_id_updated_at", "ix_applications_job_id",
            "ix_applications_resume_id", "ix_applications_ats_analysis_id"} <= set(application_indexes)
    application_fks = {fk["referred_table"]: fk["options"].get("ondelete")
                       for fk in inspector.get_foreign_keys("applications")}
    assert application_fks == {"users": "CASCADE", "jobs": "SET NULL", "resumes": "SET NULL",
                               "ats_analyses": "SET NULL"}
    for child in ("application_status_events", "application_documents"):
        child_fks = {fk["referred_table"]: fk["options"].get("ondelete") for fk in inspector.get_foreign_keys(child)}
        assert child_fks == {"applications": "CASCADE", "users": "CASCADE"}
    document_indexes = {ix["name"]: ix for ix in inspector.get_indexes("application_documents")}
    assert document_indexes["uq_application_documents_one_active"]["unique"] == 1
    document_unique = {tuple(uc["column_names"]) for uc in inspector.get_unique_constraints("application_documents")}
    assert ("application_id", "kind", "version") in document_unique

    # No table, column, index, or nullability drift between migrations and models.
    assert _drift(context) == []

    # 0007 down, up again (with existing earlier data), and down: earlier tables are untouched.
    sqlite_connection.exec_driver_sql(
        "INSERT INTO users (id, email, hashed_password, full_name, is_active, is_admin) "
        "VALUES ('00000000000000000000000000000001', 'keep@example.com', 'x', 'Keep', 1, 0)"
    )
    with Operations.context(context):
        phase7.downgrade()
    remaining = set(inspect(sqlite_connection).get_table_names())
    assert not (PHASE7_TABLES & remaining)
    assert PHASE2_TABLES | PHASE3_TABLES | PHASE4_TABLES | PHASE5_TABLES | PHASE6_TABLES <= remaining
    with Operations.context(context):
        phase7.upgrade()
    assert PHASE7_TABLES <= set(inspect(sqlite_connection).get_table_names())
    assert _drift(context) == []
    assert sqlite_connection.exec_driver_sql("SELECT count(*) FROM users").scalar() == 1
    with Operations.context(context):
        phase7.downgrade()
    assert not (PHASE7_TABLES & set(inspect(sqlite_connection).get_table_names()))
    assert sqlite_connection.exec_driver_sql("SELECT count(*) FROM users").scalar() == 1

    with Operations.context(context):
        phase6.downgrade()
    remaining = set(inspect(sqlite_connection).get_table_names())
    assert not (PHASE6_TABLES & remaining)
    assert PHASE2_TABLES | PHASE3_TABLES | PHASE4_TABLES | PHASE5_TABLES <= remaining

    with Operations.context(context):
        phase5.downgrade()
    remaining = set(inspect(sqlite_connection).get_table_names())
    assert not (PHASE5_TABLES & remaining)
    assert PHASE2_TABLES | PHASE3_TABLES | PHASE4_TABLES <= remaining

    with Operations.context(context):
        phase4.downgrade()
    remaining = set(inspect(sqlite_connection).get_table_names())
    assert not (PHASE4_TABLES & remaining)
    assert PHASE2_TABLES | PHASE3_TABLES <= remaining
    assert "is_admin" not in {column["name"] for column in inspect(sqlite_connection).get_columns("users")}

    with Operations.context(context):
        phase3.downgrade()
    remaining = set(inspect(sqlite_connection).get_table_names())
    assert not (PHASE3_TABLES & remaining)
    assert PHASE2_TABLES <= remaining  # Phase 2 data is untouched by the Phase 3 downgrade

    with Operations.context(context):
        phase2.downgrade()
    assert not (PHASE2_TABLES & set(inspect(sqlite_connection).get_table_names()))


@pytest.mark.integration
@requires_postgres
def test_postgres_migrations_round_trip() -> None:
    config = alembic_config()

    command.downgrade(config, "0006_ats_analyzer")
    command.upgrade(config, "head")
    command.downgrade(config, "0005_job_matching")
    command.upgrade(config, "head")
    command.downgrade(config, "0004_job_discovery")
    command.upgrade(config, "head")
    command.downgrade(config, "0003_resume_intelligence")
    command.upgrade(config, "head")
    command.downgrade(config, "0002_users_auth_sessions")
    command.upgrade(config, "head")
    command.downgrade(config, "0001_enable_pgvector")
    command.upgrade(config, "head")
