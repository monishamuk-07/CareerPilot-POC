"""Application copilot tables on a real PostgreSQL database (integration; needs TEST_DATABASE_URL).

Migration 0007 round trips, JSONB storage, partial unique indexes, check constraints and cascades are
checked at the database level, with raw SQL where the ORM could hide a missing constraint.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic import command
from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models.application import Application, ApplicationDocument, ApplicationStatusEvent
from app.models.ats_analysis import AtsAnalysis
from app.models.user import User
from app.tests.ats_factories import JD_TEXT, store_resume
from app.tests.conftest import alembic_config, requires_postgres
from app.tests.match_factories import seed_job

pytestmark = [pytest.mark.integration, requires_postgres]

PHASE7_TABLES = {"applications", "application_status_events", "application_documents"}
NOW = datetime(2026, 12, 15, tzinfo=UTC)


def _user(db: Session, email: str) -> User:
    user = User(email=email, full_name="PG", hashed_password="x" * 60)
    db.add(user)
    db.commit()
    return user


def _application(user: User, **values: Any) -> Application:
    defaults: dict[str, Any] = {"user_id": user.id, "source_type": "custom", "job_title": "Engineer",
                                "job_description": JD_TEXT, "status": "saved", "status_changed_at": NOW}
    return Application(**(defaults | values))


def _document(application: Application, **values: Any) -> ApplicationDocument:
    defaults: dict[str, Any] = {"application_id": application.id, "user_id": application.user_id,
                                "kind": "cover_letter", "version": 1, "status": "queued", "options": {"tone": "warm"},
                                "facts_fingerprint": "f" * 64, "jd_fingerprint": "j" * 64}
    return ApplicationDocument(**(defaults | values))


def test_phase6_data_survives_0007_downgrade_and_upgrade(
    session_factory: sessionmaker[Session], db_engine: Engine
) -> None:
    with session_factory() as session:
        owner = _user(session, "pg7@example.com")
        resume = store_resume(session, owner)
        analysis = AtsAnalysis(user_id=owner.id, resume_id=resume.id, source_type="custom", job_description=JD_TEXT,
                               status="succeeded", resume_fingerprint="r" * 64, jd_fingerprint="j" * 64,
                               scoring_version="v1")
        session.add(analysis)
        session.commit()
        session.add(_application(owner, resume_id=resume.id, ats_analysis_id=analysis.id))
        session.commit()
        analysis_id = analysis.id

    config = alembic_config()
    command.downgrade(config, "0006_ats_analyzer")
    tables = set(inspect(db_engine).get_table_names())
    assert not (PHASE7_TABLES & tables)
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM ats_analyses WHERE id = :id"),
                                  {"id": analysis_id}).scalar() == 1

    command.upgrade(config, "head")
    assert PHASE7_TABLES <= set(inspect(db_engine).get_table_names())
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0007_application_copilot"
        assert connection.execute(text("SELECT count(*) FROM applications")).scalar() == 0
        assert connection.execute(text("SELECT count(*) FROM ats_analyses")).scalar() == 1


def test_schema_types_and_indexes(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        types = dict(connection.execute(text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name = 'application_documents' AND column_name IN ('options', 'content', 'validation')"
        )).all())
        indexes = dict(connection.execute(text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename IN ('applications', 'application_documents')"
        )).all())
        fks = [row[0] for row in connection.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'applications'::regclass AND contype = 'f'"
        )).all()]
    assert types == {"options": "jsonb", "content": "jsonb", "validation": "jsonb"}
    assert "UNIQUE" in indexes["uq_applications_user_job"] and "job_id IS NOT NULL" in indexes["uq_applications_user_job"]
    active = indexes["uq_application_documents_one_active"]
    assert "UNIQUE" in active and "queued" in active and "running" in active
    for target in ("jobs(id) ON DELETE SET NULL", "resumes(id) ON DELETE SET NULL",
                   "ats_analyses(id) ON DELETE SET NULL", "users(id) ON DELETE CASCADE"):
        assert any(target in definition for definition in fks), target


def test_a_job_is_tracked_once_per_user(db: Session) -> None:
    ada, bob = _user(db, "ada7@example.com"), _user(db, "bob7@example.com")
    job = seed_job(db, 1)
    db.add(_application(ada, source_type="job", job_id=job.id, job_description=None))
    db.commit()
    db.add(_application(ada, source_type="job", job_id=job.id, job_description=None))
    with pytest.raises(IntegrityError, match="uq_applications_user_job"):
        db.commit()
    db.rollback()
    # Another user, and any number of pasted descriptions, are independent.
    db.add_all([_application(bob, source_type="job", job_id=job.id, job_description=None),
                _application(ada), _application(ada)])
    db.commit()
    assert db.scalar(select(func.count()).select_from(Application)) == 4


def test_one_active_document_per_kind(db: Session) -> None:
    owner = _user(db, "doc7@example.com")
    application = _application(owner)
    db.add(application)
    db.commit()
    db.add(_document(application))
    db.commit()
    db.add(_document(application, version=2, status="running"))
    with pytest.raises(IntegrityError, match="uq_application_documents_one_active"):
        db.commit()
    db.rollback()
    db.add(_document(application, version=1, status="succeeded"))
    with pytest.raises(IntegrityError):  # (application, kind, version) is unique
        db.commit()
    db.rollback()
    db.add_all([_document(application, version=2, status="succeeded"),
                _document(application, version=1, kind="interview_prep", status="running")])
    db.commit()


@pytest.mark.parametrize(
    ("factory", "values"),
    [
        ("application", {"status": "hired"}),
        ("application", {"source_type": "job"}),  # a job application never stores a description
        ("application", {"source_type": "custom", "job_description": None}),
        ("document", {"kind": "resume"}),
        ("document", {"status": "done"}),
        ("document", {"version": 0}),
        ("document", {"method": "magic"}),
    ],
)
def test_check_constraints_reject_invalid_rows(db: Session, factory: str, values: dict[str, Any]) -> None:
    owner = _user(db, f"ck-{uuid.uuid4().hex[:6]}@example.com")
    application = _application(owner)
    db.add(application)
    db.commit()
    db.add(_application(owner, **values) if factory == "application" else _document(application, **values))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_deletes_cascade_or_detach(db: Session) -> None:
    owner = _user(db, "cascade7@example.com")
    resume = store_resume(db, owner)
    job = seed_job(db, 2)
    application = _application(owner, source_type="job", job_id=job.id, job_description=None, resume_id=resume.id)
    db.add(application)
    db.commit()
    db.add_all([_document(application, status="succeeded"),
                ApplicationStatusEvent(application_id=application.id, user_id=owner.id, to_status="saved",
                                       occurred_at=NOW)])
    db.commit()
    application_id = application.id

    db.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job.id})
    db.execute(text("DELETE FROM resumes WHERE id = :id"), {"id": resume.id})
    db.commit()
    db.expire_all()
    kept = db.get(Application, application_id)
    assert kept is not None and kept.job_id is None and kept.resume_id is None and kept.job_title == "Engineer"

    db.execute(text("DELETE FROM applications WHERE id = :id"), {"id": application_id})
    db.commit()
    assert db.scalar(select(func.count()).select_from(ApplicationDocument)) == 0
    assert db.scalar(select(func.count()).select_from(ApplicationStatusEvent)) == 0
