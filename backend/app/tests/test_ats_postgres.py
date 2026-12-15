"""ATS analyzer on a real PostgreSQL database (integration; needs TEST_DATABASE_URL).

Constraints, JSONB storage, cascades and migrations are checked at the database level here, with raw
SQL where the ORM could hide a missing constraint. The schema is built by the Alembic migrations.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models.ats_analysis import AtsAnalysis, AtsKeywordResult, AtsScoreComponent
from app.models.job import Job
from app.models.resume import Resume
from app.models.user import User
from app.services import ats_runner
from app.services.ats_runner import AtsRunner
from app.services.ats_runtime import AtsRuntime
from app.tests.ats_factories import JD_TEXT, store_resume
from app.tests.conftest import alembic_config, requires_postgres
from app.tests.helpers import csrf_headers, register
from app.tests.match_factories import seed_job

pytestmark = [pytest.mark.integration, requires_postgres]

ATS = "/api/v1/ats"
ATS_TABLES = {"ats_analyses", "ats_score_components", "ats_keyword_results", "ats_structure_checks", "ats_recommendations"}


def _account(make_client: Callable[[], TestClient], db: Session, email: str) -> tuple[TestClient, User]:
    client = make_client()
    assert register(client, email=email).status_code == 201
    account = db.scalar(select(User).where(User.email == email))
    assert account is not None
    return client, account


def _row(user: User, resume: Resume, **values: Any) -> AtsAnalysis:
    defaults: dict[str, Any] = {
        "user_id": user.id, "resume_id": resume.id, "source_type": "custom", "job_description": JD_TEXT,
        "status": "queued", "resume_fingerprint": "r" * 64, "jd_fingerprint": "j" * 64, "scoring_version": "v1",
    }
    return AtsAnalysis(**(defaults | values))


def _analyze(client: TestClient, body: dict[str, Any]) -> str:
    response = client.post(f"{ATS}/analyze", json=body, headers=csrf_headers(client))
    assert response.status_code == 202, response.text
    return str(response.json()["analysis"]["id"])


# --------------------------------------------------------------------------- migrations
def test_phase5_data_survives_0006_downgrade_and_upgrade(
    session_factory: sessionmaker[Session], db_engine: Engine
) -> None:
    with session_factory() as session:
        owner = User(email="pg@example.com", full_name="PG", hashed_password="x" * 60)
        session.add(owner)
        session.commit()
        resume = store_resume(session, owner)
        job = seed_job(session, 3)
        session.add(_row(owner, resume, status="succeeded"))
        session.commit()
        resume_id, job_id = resume.id, job.id

    config = alembic_config()
    command.downgrade(config, "0005_job_matching")
    tables = set(inspect(db_engine).get_table_names())
    assert not (ATS_TABLES & tables)
    assert {"users", "resumes", "jobs", "match_runs", "job_matches"} <= tables
    with db_engine.connect() as connection:  # Phase 5 rows untouched by the downgrade
        assert connection.execute(text("SELECT count(*) FROM resumes WHERE id = :id"), {"id": resume_id}).scalar() == 1
        assert connection.execute(text("SELECT count(*) FROM jobs WHERE id = :id"), {"id": job_id}).scalar() == 1

    command.upgrade(config, "head")
    assert ATS_TABLES <= set(inspect(db_engine).get_table_names())
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007_application_copilot"
        assert connection.execute(text("SELECT count(*) FROM ats_analyses")).scalar() == 0
        assert connection.execute(text("SELECT count(*) FROM resumes")).scalar() == 1


def test_schema_types_and_indexes(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        types = dict(connection.execute(text(
            "SELECT table_name || '.' || column_name, data_type FROM information_schema.columns "
            "WHERE table_name LIKE 'ats_%' AND data_type IN ('jsonb', 'json')"
        )).all())
        indexes = dict(connection.execute(text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'ats_analyses'"
        )).all())
        fks = dict(connection.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'ats_analyses'::regclass AND contype = 'f'"
        )).all())
    assert {"ats_analyses.jd_requirements", "ats_analyses.details", "ats_keyword_results.sections",
            "ats_structure_checks.details", "ats_score_components.explanation"} <= set(types)
    assert set(types.values()) == {"jsonb"}
    active = indexes["uq_ats_analyses_one_active"]
    assert "UNIQUE" in active and "WHERE" in active and "queued" in active and "running" in active
    owner_fk = fks["fk_ats_analyses_resume_owner"]
    assert "(resume_id, user_id) REFERENCES resumes(id, user_id) ON DELETE CASCADE" in owner_fk
    assert any("REFERENCES jobs(id) ON DELETE SET NULL" in definition for definition in fks.values())


# --------------------------------------------------------------------------- constraints
def test_one_active_analysis_per_resume_and_description(db: Session) -> None:
    owner = User(email="a@example.com", full_name="A", hashed_password="x" * 60)
    db.add(owner)
    db.commit()
    resume = store_resume(db, owner)
    db.add(_row(owner, resume, status="queued"))
    db.commit()

    db.add(_row(owner, resume, status="running"))
    with pytest.raises(IntegrityError, match="uq_ats_analyses_one_active"):
        db.commit()
    db.rollback()

    # Finished analyses of the same inputs are history, not duplicates; other descriptions are independent.
    db.add_all([_row(owner, resume, status="succeeded"), _row(owner, resume, status="failed"),
                _row(owner, resume, status="queued", jd_fingerprint="k" * 64)])
    db.commit()
    assert db.scalar(select(func.count()).select_from(AtsAnalysis)) == 4


def test_resume_must_belong_to_the_analysis_owner(db: Session) -> None:
    ada = User(email="ada@example.com", full_name="Ada", hashed_password="x" * 60)
    bob = User(email="bob@example.com", full_name="Bob", hashed_password="x" * 60)
    db.add_all([ada, bob])
    db.commit()
    ada_resume = store_resume(db, ada)
    db.add(_row(bob, ada_resume))
    with pytest.raises(IntegrityError, match="fk_ats_analyses_resume_owner"):
        db.commit()
    db.rollback()


def test_check_constraints_reject_invalid_rows(db: Session) -> None:
    owner = User(email="c@example.com", full_name="C", hashed_password="x" * 60)
    db.add(owner)
    db.commit()
    resume = store_resume(db, owner)
    for values in ({"status": "done"}, {"source_type": "job"}, {"overall_score": 101.0, "status": "succeeded"},
                   {"data_completeness": 1.5, "status": "succeeded"}):
        db.add(_row(owner, resume, **values))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# --------------------------------------------------------------------------- full flow on PostgreSQL
def test_full_flow_jsonb_cascades_and_job_removal(make_client: Callable[[], TestClient], db: Session,
                                                  db_engine: Engine) -> None:
    client, account = _account(make_client, db, "flow@example.com")
    resume = store_resume(db, account)
    job = seed_job(db, 4)
    custom_id = _analyze(client, {"resume_id": str(resume.id), "job_description": JD_TEXT,
                                  "job_title": "Ingénieur backend ✓"})
    job_id = _analyze(client, {"resume_id": str(resume.id), "job_id": str(job.id)})

    with db_engine.connect() as connection:
        # JSONB is queryable with PostgreSQL operators and keeps non-ASCII text intact.
        basis = connection.execute(text("SELECT details->>'keyword_basis' FROM ats_analyses WHERE id = :id"),
                                   {"id": custom_id}).scalar()
        assert basis == "required"
        required = connection.execute(text(
            "SELECT jsonb_array_length(jd_requirements->'required_skills') FROM ats_analyses WHERE id = :id"
        ), {"id": custom_id}).scalar()
        assert required == 4
        with_hipaa = connection.execute(text(
            "SELECT count(*) FROM ats_analyses WHERE jd_requirements->'domain_terms' @> '[{\"term\": \"HIPAA\"}]'"
        )).scalar()
        assert with_hipaa >= 1
        assert connection.execute(text("SELECT job_title FROM ats_analyses WHERE id = :id"),
                                  {"id": custom_id}).scalar() == "Ingénieur backend ✓"

    history = client.get(f"{ATS}/analyses").json()
    assert history["total"] == 2 and {item["id"] for item in history["items"]} == {custom_id, job_id}
    assert client.get(f"{ATS}/analyses/{custom_id}/report").content.startswith(b"%PDF")

    # Removing the job with raw SQL: the database itself sets job_id to NULL and the result becomes outdated.
    with db_engine.begin() as connection:
        connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job.id})
    detail = client.get(f"{ATS}/analyses/{job_id}").json()
    assert detail["job_id"] is None and "job_removed" in detail["stale_reasons"]

    # Removing the resume with raw SQL cascades to analyses and every child table.
    with db_engine.begin() as connection:
        connection.execute(text("DELETE FROM resumes WHERE id = :id"), {"id": resume.id})
        for table in ATS_TABLES:
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0


def test_retry_and_rerun_on_postgres(make_client: Callable[[], TestClient], db: Session) -> None:
    client, account = _account(make_client, db, "retry@example.com")
    resume = store_resume(db, account)
    analysis_id = _analyze(client, {"resume_id": str(resume.id), "job_description": JD_TEXT})
    row = db.get(AtsAnalysis, uuid.UUID(analysis_id))
    assert row is not None
    row.status, row.error_code = "failed", "internal_error"
    db.commit()

    assert client.post(f"{ATS}/analyses/{analysis_id}/retry", headers=csrf_headers(client)).status_code == 202
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(AtsScoreComponent).where(
        AtsScoreComponent.analysis_id == row.id)) == 5  # replaced, not duplicated
    rerun = client.post(f"{ATS}/analyses/{analysis_id}/rerun", headers=csrf_headers(client))
    assert rerun.status_code == 202 and rerun.json()["analysis"]["id"] != analysis_id
    assert client.get(f"{ATS}/analyses").json()["total"] == 2


def test_failure_while_saving_results_rolls_back_everything(
    db: Session, ats_runtime: AtsRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = User(email="rb@example.com", full_name="RB", hashed_password="x" * 60)
    db.add(owner)
    db.commit()
    resume = store_resume(db, owner)
    analysis = _row(owner, resume)
    db.add(analysis)
    db.commit()

    # Every keyword gets the same key, so the (analysis_id, keyword_key) constraint fails at commit time.
    monkeypatch.setattr(ats_runner, "key", lambda _value: "same")
    with pytest.raises(IntegrityError):
        AtsRunner(ats_runtime).process(analysis.id, final_attempt=True)

    db.expire_all()
    stored = db.get(AtsAnalysis, analysis.id)
    assert stored is not None
    assert (stored.status, stored.error_code, stored.overall_score) == ("failed", "internal_error", None)
    for model in (AtsScoreComponent, AtsKeywordResult):
        assert db.scalar(select(func.count()).select_from(model)) == 0  # no partial results were kept


def test_job_rows_are_not_copied(make_client: Callable[[], TestClient], db: Session) -> None:
    client, account = _account(make_client, db, "copy@example.com")
    job = seed_job(db, 5)
    analysis_id = _analyze(client, {"resume_id": str(store_resume(db, account).id), "job_id": str(job.id)})
    stored = db.get(AtsAnalysis, uuid.UUID(analysis_id))
    assert stored is not None and stored.job_description is None
    assert db.get(Job, job.id) is not None
