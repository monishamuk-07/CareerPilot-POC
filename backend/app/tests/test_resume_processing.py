"""Pipeline tests: idempotency, duplicate tasks, failure states, queueing, and the Celery task."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CandidateProfile, Resume, ResumeExtraction, User
from app.services import resume_dispatch
from app.services.resume_processing import SKIPPED, ResumeProcessor
from app.services.resume_runtime import ResumeRuntime
from app.storage import LocalFileStorage
from app.storage.base import new_storage_key
from app.tests.fakes import FakeLLMProvider
from app.tests.resume_factories import make_blank_pdf, make_text_pdf, valid_llm_answer


@pytest.fixture
def user(db: Session) -> User:
    account = User(full_name="Ada Lovelace", email="ada@example.com", hashed_password="x")
    db.add(account)
    db.commit()
    return account


def _stored_resume(db: Session, storage: LocalFileStorage, user: User, data: bytes | None = None, **fields: object) -> Resume:
    key = new_storage_key(user.id, "pdf")
    storage.save(key, data if data is not None else make_text_pdf())
    resume = Resume(
        user_id=user.id, original_filename="cv.pdf", storage_key=key, file_type="pdf",
        mime_type="application/pdf", file_size=100, sha256="0" * 64,
        created_at=datetime.now(UTC), **fields,
    )
    db.add(resume)
    db.commit()
    return resume


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_successful_processing_persists_extraction_and_profile(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> None:
    resume = _stored_resume(db, resume_storage, user)
    fake_llm.queue(valid_llm_answer())

    assert ResumeProcessor(resume_runtime).process(resume.id) == "completed"

    db.expire_all()
    stored = db.get(Resume, resume.id)
    assert stored is not None
    assert stored.processing_status == "completed"
    assert stored.processed_at is not None and stored.attempt_count == 1
    extraction = db.scalar(select(ResumeExtraction))
    assert extraction is not None
    assert extraction.user_id == user.id
    assert extraction.data["personal"]["full_name"] == "Ada Lovelace"
    assert extraction.schema_version == "1.0"
    assert (extraction.llm_provider, extraction.llm_model) == ("fake", "fake-model")
    profile = db.scalar(select(CandidateProfile))
    assert profile is not None and profile.source_resume_id == resume.id


def test_duplicate_task_for_a_finished_resume_is_a_no_op(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> None:
    resume = _stored_resume(db, resume_storage, user)
    fake_llm.queue(valid_llm_answer())
    processor = ResumeProcessor(resume_runtime)

    processor.process(resume.id)
    assert processor.process(resume.id) == SKIPPED  # the redelivered task does nothing

    assert len(fake_llm.calls) == 1
    assert _count(db, ResumeExtraction) == 1
    assert _count(db, CandidateProfile) == 1


def test_task_for_a_resume_still_processing_elsewhere_is_skipped(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> None:
    resume = _stored_resume(
        db, resume_storage, user, processing_status="processing", processing_started_at=datetime.now(UTC)
    )

    assert ResumeProcessor(resume_runtime).process(resume.id) == SKIPPED
    assert fake_llm.calls == []


def test_abandoned_processing_is_reclaimed_and_reuses_the_extraction_row(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> None:
    """A worker died after saving the extraction but before finishing: the rerun updates, not duplicates."""
    resume = _stored_resume(db, resume_storage, user)
    fake_llm.queue(valid_llm_answer(), valid_llm_answer())
    ResumeProcessor(resume_runtime).process(resume.id)
    stored = db.get(Resume, resume.id)
    assert stored is not None
    stored.processing_status = "processing"
    stored.processing_started_at = datetime.now(UTC) - timedelta(hours=2)
    db.commit()

    assert ResumeProcessor(resume_runtime).process(resume.id) == "completed"

    assert _count(db, ResumeExtraction) == 1
    db.expire_all()
    assert db.get(Resume, resume.id).attempt_count == 2  # type: ignore[union-attr]


def test_unknown_resume_id_is_skipped(resume_runtime: ResumeRuntime) -> None:
    assert ResumeProcessor(resume_runtime).process(uuid.uuid4()) == SKIPPED


def test_missing_stored_file_fails_without_losing_the_record(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage
) -> None:
    resume = _stored_resume(db, resume_storage, user)
    resume_storage.delete(resume.storage_key)

    assert ResumeProcessor(resume_runtime).process(resume.id) == "failed"

    db.expire_all()
    stored = db.get(Resume, resume.id)
    assert stored is not None and stored.error_code == "file_missing"


def test_document_without_text_fails_with_no_text(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> None:
    resume = _stored_resume(db, resume_storage, user, data=make_blank_pdf())

    ResumeProcessor(resume_runtime).process(resume.id)

    db.expire_all()
    assert db.get(Resume, resume.id).error_code == "no_text"  # type: ignore[union-attr]
    assert fake_llm.calls == []


def test_disabled_llm_keeps_extracted_text_and_reports_not_configured(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage
) -> None:
    resume = _stored_resume(db, resume_storage, user)
    runtime = ResumeRuntime(
        settings=resume_runtime.settings,
        storage=resume_storage,
        session_factory=resume_runtime.session_factory,
        llm_provider_factory=lambda: None,
    )

    assert ResumeProcessor(runtime).process(resume.id) == "failed"

    db.expire_all()
    stored = db.get(Resume, resume.id)
    assert stored is not None
    assert stored.error_code == "llm_not_configured"
    assert stored.extracted_text and "Analytical Engines" in stored.extracted_text


def test_unexpected_crash_is_recorded_as_internal_error(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage
) -> None:
    resume = _stored_resume(db, resume_storage, user)

    class ExplodingProvider(FakeLLMProvider):
        def complete_json(self, messages, json_schema):  # type: ignore[no-untyped-def]
            raise RuntimeError("secret resume text should never be logged")

    runtime = ResumeRuntime(
        settings=resume_runtime.settings, storage=resume_storage,
        session_factory=resume_runtime.session_factory, llm_provider_factory=ExplodingProvider,
    )

    assert ResumeProcessor(runtime).process(resume.id) == "failed"

    db.expire_all()
    stored = db.get(Resume, resume.id)
    assert stored is not None and stored.error_code == "internal_error"
    assert "secret" not in (stored.extraction_error or "")


def test_processing_logs_contain_no_resume_content(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage,
    fake_llm: FakeLLMProvider, caplog: pytest.LogCaptureFixture,
) -> None:
    resume = _stored_resume(db, resume_storage, user)
    fake_llm.queue(valid_llm_answer())

    with caplog.at_level("DEBUG"):
        ResumeProcessor(resume_runtime).process(resume.id)

    logged = caplog.text
    for sensitive in ("Ada", "Lovelace", "ada@example.com", "7946", "Analytical Engines", "cv.pdf"):
        assert sensitive not in logged


def test_older_resume_finishing_late_does_not_replace_newer_profile_source(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage, fake_llm: FakeLLMProvider
) -> None:
    older = _stored_resume(db, resume_storage, user)
    newer = _stored_resume(db, resume_storage, user)
    older.created_at = newer.created_at - timedelta(minutes=5)
    db.commit()
    fake_llm.queue(valid_llm_answer(), valid_llm_answer())
    processor = ResumeProcessor(resume_runtime)

    processor.process(newer.id)
    processor.process(older.id)

    profile = db.scalar(select(CandidateProfile))
    db.refresh(profile)  # type: ignore[arg-type]
    assert profile is not None and profile.source_resume_id == newer.id


# ------------------------------------------------------------------ dispatch and Celery
def test_celery_dispatch_publishes_only_the_resume_id(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.workers import tasks

    resume = _stored_resume(db, resume_storage, user)
    published: list[dict] = []  # type: ignore[type-arg]
    monkeypatch.setattr(tasks.process_resume_task, "apply_async", lambda **kwargs: published.append(kwargs))
    celery_runtime = ResumeRuntime(
        settings=resume_runtime.settings.model_copy(update={"resume_processing_mode": "celery"}),
        storage=resume_storage, session_factory=resume_runtime.session_factory,
        llm_provider_factory=resume_runtime.llm_provider_factory,
    )

    resume_dispatch.dispatch_resume_processing(celery_runtime, resume.id, BackgroundTasks())

    assert published == [{"args": [str(resume.id)], "retry": False}]


def test_unreachable_broker_marks_resume_failed_and_retryable(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kombu.exceptions import OperationalError

    from app.workers import tasks

    resume = _stored_resume(db, resume_storage, user)

    def refuse(**_kwargs: object) -> None:
        raise OperationalError("Error 10061 connecting to localhost:6379")

    monkeypatch.setattr(tasks.process_resume_task, "apply_async", refuse)
    celery_runtime = ResumeRuntime(
        settings=resume_runtime.settings.model_copy(update={"resume_processing_mode": "celery"}),
        storage=resume_storage, session_factory=resume_runtime.session_factory,
        llm_provider_factory=resume_runtime.llm_provider_factory,
    )

    resume_dispatch.dispatch_resume_processing(celery_runtime, resume.id, BackgroundTasks())

    db.expire_all()
    stored = db.get(Resume, resume.id)
    assert stored is not None
    assert (stored.processing_status, stored.error_code) == ("failed", "queue_unavailable")


def test_celery_task_runs_the_pipeline_and_tolerates_bad_ids(
    db: Session, user: User, resume_runtime: ResumeRuntime, resume_storage: LocalFileStorage,
    fake_llm: FakeLLMProvider, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import resume_runtime as runtime_module
    from app.workers.celery_app import celery_app
    from app.workers.tasks import process_resume_task

    assert "careerpilot.resumes.process" in celery_app.tasks
    monkeypatch.setattr(runtime_module, "get_resume_runtime", lambda: resume_runtime)
    resume = _stored_resume(db, resume_storage, user)
    fake_llm.queue(valid_llm_answer())

    assert process_resume_task.run(str(resume.id)) == "completed"
    assert process_resume_task.run(str(resume.id)) == SKIPPED
    assert process_resume_task.run("../../not-a-uuid") == "invalid"
