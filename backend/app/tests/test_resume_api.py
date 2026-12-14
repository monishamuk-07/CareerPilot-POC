"""API tests for resume upload, processing, status, download, retry, delete, and isolation.

Processing runs inline (FastAPI background task) against the fake LLM, so a
request that uploads a file returns only after the pipeline has finished.
Runs on SQLite by default, or PostgreSQL when TEST_DATABASE_URL is set.
"""

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.base import LLMTimeoutError
from app.models import CandidateProfile, Resume, ResumeExtraction
from app.storage import LocalFileStorage
from app.tests.fakes import FakeLLMProvider
from app.tests.helpers import (
    DOCX_MIME,
    PDF_MIME,
    RESUMES,
    csrf_headers,
    register,
    upload,
)
from app.tests.resume_factories import (
    make_docx,
    make_image_pdf,
    make_text_pdf,
    valid_llm_answer,
)

STATUS_KEYS = {"processing_status", "error_code", "extraction_error", "can_retry"}


def _stored_files(storage: LocalFileStorage) -> list[Path]:
    return [p for p in storage.root.rglob("*") if p.is_file()] if storage.root.exists() else []


# ------------------------------------------------------------------ successful uploads
def test_upload_valid_pdf_is_processed_into_a_profile(
    client: TestClient, db: Session, fake_llm: FakeLLMProvider, resume_storage: LocalFileStorage
) -> None:
    register(client)
    fake_llm.queue(valid_llm_answer())

    response = upload(client, make_text_pdf(), "Ada CV.pdf")

    assert response.status_code == 202
    body = response.json()
    assert body["processing_status"] == "uploaded"  # returned before processing finished
    assert body["original_filename"] == "Ada CV.pdf"
    assert body["file_type"] == "pdf"
    assert "storage_key" not in body and "extracted_text" not in body and "sha256" not in body
    assert response.headers["cache-control"] == "no-store"

    resume_id = body["id"]
    status = client.get(f"{RESUMES}/{resume_id}/status").json()
    assert status["processing_status"] == "completed"
    assert status["has_extraction"] is True

    profile = client.get(f"{RESUMES}/{resume_id}/profile").json()
    assert profile["data"]["personal"]["full_name"] == "Ada Lovelace"
    assert profile["data"]["personal"]["email"] == "ada@example.com"
    assert profile["total_experience_years"] is not None
    assert profile["needs_review"] is False

    stored = db.get(Resume, uuid.UUID(resume_id))
    assert stored is not None and stored.extracted_text and "Analytical Engines" in stored.extracted_text
    files = _stored_files(resume_storage)
    assert len(files) == 1
    assert files[0].name != "Ada CV.pdf"  # the client's filename is never used on disk
    assert files[0].read_bytes()[:5] == b"%PDF-"


def test_upload_valid_docx_is_processed(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    answer = valid_llm_answer()
    answer["certifications"] = []
    answer["projects"] = []
    answer["education"][0]["grade"] = None
    answer["work_experience"] = answer["work_experience"][:1]
    answer["skills"]["frameworks"] = ["FastAPI"]
    answer["skills"]["ai_ml"] = []
    answer["skills"]["cloud_devops"] = []
    answer["achievements"] = []
    fake_llm.queue(answer)

    response = upload(client, make_docx(), "cv.docx", DOCX_MIME)

    assert response.status_code == 202
    resume_id = response.json()["id"]
    assert client.get(f"{RESUMES}/{resume_id}/status").json()["processing_status"] == "completed"
    data = client.get(f"{RESUMES}/{resume_id}/profile").json()["data"]
    # The LinkedIn URL only exists as a hyperlink target behind the text "LinkedIn".
    assert data["personal"]["linkedin_url"] == "https://www.linkedin.com/in/ada-lovelace"
    assert data["personal"]["phone"] == "+44 20 7946 0958"


# ------------------------------------------------------------------ rejected uploads
@pytest.mark.parametrize(
    ("data", "filename", "content_type", "status"),
    [
        (make_text_pdf(), "resume.txt", "text/plain", 415),
        (make_text_pdf(), "resume.exe", "application/octet-stream", 415),
        (b"MZ\x90\x00 executable bytes", "resume.pdf", PDF_MIME, 415),  # wrong signature
        (make_docx(), "resume.pdf", PDF_MIME, 415),  # DOCX renamed to .pdf
        (make_text_pdf(), "resume.pdf", "image/png", 415),  # MIME contradicts extension
        (b"", "resume.pdf", PDF_MIME, 422),  # empty
        (b"%PDF-1.7\ngarbage that is not a pdf\n%%EOF", "resume.pdf", PDF_MIME, 422),  # malformed PDF
        (b"PK\x03\x04" + b"\x00broken" * 40, "resume.docx", DOCX_MIME, 422),  # malformed DOCX
    ],
    ids=[
        "txt-extension",
        "exe-extension",
        "pdf-name-exe-bytes",
        "docx-renamed-pdf",
        "mime-mismatch",
        "empty",
        "malformed-pdf",
        "malformed-docx",
    ],
)
def test_invalid_uploads_are_rejected_and_nothing_is_stored(
    client: TestClient,
    db: Session,
    resume_storage: LocalFileStorage,
    data: bytes,
    filename: str,
    content_type: str,
    status: int,
) -> None:
    register(client)

    response = upload(client, data, filename, content_type)

    assert response.status_code == status
    assert isinstance(response.json()["detail"], str)
    assert db.scalar(select(func.count()).select_from(Resume)) == 0
    assert _stored_files(resume_storage) == []


def test_oversized_upload_is_rejected_with_413(client: TestClient, db: Session) -> None:
    register(client)
    limit = client.get(f"{RESUMES}/upload-policy").json()["max_upload_bytes"]
    data = make_text_pdf()
    oversized = data + b"\n%" + b"0" * (limit + 1 - len(data))

    response = upload(client, oversized)

    assert response.status_code == 413
    assert db.scalar(select(func.count()).select_from(Resume)) == 0


def test_far_oversized_body_is_cut_off_before_parsing(client: TestClient) -> None:
    register(client)
    huge = b"%PDF-" + b"0" * (6 * 1024 * 1024)

    response = upload(client, huge)

    assert response.status_code == 413
    assert "MB limit" in response.json()["detail"]


def test_streamed_oversized_body_without_content_length_is_413(client: TestClient, db: Session) -> None:
    """A chunked body has no Content-Length: the bytes received are counted instead."""
    register(client)
    boundary = "cpboundary"

    def body():  # type: ignore[no-untyped-def]
        yield (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.pdf\"\r\n"
            "Content-Type: application/pdf\r\n\r\n%PDF-"
        ).encode()
        for _ in range(7):
            yield b"0" * (1024 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    response = client.post(
        f"{RESUMES}/upload",
        content=body(),
        headers={**csrf_headers(client), "content-type": f"multipart/form-data; boundary={boundary}"},
    )

    assert response.status_code == 413
    assert db.scalar(select(func.count()).select_from(Resume)) == 0


def test_upload_requires_a_file_field(client: TestClient) -> None:
    register(client)
    response = client.post(f"{RESUMES}/upload", headers=csrf_headers(client), data={"x": "1"})
    assert response.status_code == 422


# ------------------------------------------------------------------ authentication, CSRF, limits
def test_upload_without_authentication_is_401(client: TestClient) -> None:
    assert upload(client, make_text_pdf(), csrf=False).status_code == 401


def test_upload_without_csrf_token_is_403(client: TestClient, db: Session) -> None:
    register(client)

    response = upload(client, make_text_pdf(), csrf=False)

    assert response.status_code == 403
    assert db.scalar(select(func.count()).select_from(Resume)) == 0


@pytest.mark.parametrize(
    "path",
    ["", "/{id}", "/{id}/status", "/{id}/profile", "/{id}/download", "/upload-policy"],
)
def test_read_endpoints_require_authentication(client: TestClient, path: str) -> None:
    assert client.get(RESUMES + path.format(id=uuid.uuid4())).status_code == 401


def test_too_many_pending_resumes_is_429(client: TestClient, db: Session, fake_llm: FakeLLMProvider) -> None:
    register(client)
    pending = 3  # default RESUME_MAX_PENDING_PER_USER
    user_id = uuid.UUID(client.get("/api/v1/auth/me").json()["id"])
    for index in range(pending):
        db.add(
            Resume(
                user_id=user_id, original_filename="x.pdf", storage_key=f"{user_id}/{uuid.uuid4().hex}.pdf",
                file_type="pdf", mime_type=PDF_MIME, file_size=10, sha256="0" * 64,
                processing_status="processing" if index else "uploaded",
            )
        )
    db.commit()

    response = upload(client, make_text_pdf())

    assert response.status_code == 429


# ------------------------------------------------------------------ processing outcomes
def test_scanned_pdf_upload_fails_with_clear_reason_and_keeps_file(
    client: TestClient, fake_llm: FakeLLMProvider, resume_storage: LocalFileStorage
) -> None:
    register(client)

    resume_id = upload(client, make_image_pdf()).json()["id"]

    status = client.get(f"{RESUMES}/{resume_id}/status").json()
    assert status["processing_status"] == "failed"
    assert status["error_code"] == "scanned_document"
    assert "OCR" in status["extraction_error"]
    assert status["can_retry"] is False
    assert fake_llm.calls == []  # no empty profile was invented
    assert len(_stored_files(resume_storage)) == 1
    assert client.get(f"{RESUMES}/{resume_id}/profile").status_code == 404


def test_llm_failure_marks_resume_failed_and_retry_succeeds(
    client: TestClient, db: Session, fake_llm: FakeLLMProvider
) -> None:
    register(client)
    fake_llm.queue(LLMTimeoutError("t"), LLMTimeoutError("t"), LLMTimeoutError("t"))

    resume_id = upload(client, make_text_pdf()).json()["id"]

    status = client.get(f"{RESUMES}/{resume_id}/status").json()
    assert {k: status[k] for k in STATUS_KEYS} == {
        "processing_status": "failed",
        "error_code": "llm_timeout",
        "extraction_error": "The AI service took too long to respond.",
        "can_retry": True,
    }
    stored = db.get(Resume, uuid.UUID(resume_id))
    assert stored is not None and stored.extracted_text  # text extraction was kept

    fake_llm.queue(valid_llm_answer())
    retry = client.post(f"{RESUMES}/{resume_id}/retry", headers=csrf_headers(client))

    assert retry.status_code == 202
    assert client.get(f"{RESUMES}/{resume_id}/status").json()["processing_status"] == "completed"
    db.expire_all()
    assert db.get(Resume, uuid.UUID(resume_id)).attempt_count == 2  # type: ignore[union-attr]


def test_invalid_llm_output_exhausts_retries_and_fails(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    fake_llm.queue("nope", "{bad", "[]")

    resume_id = upload(client, make_text_pdf()).json()["id"]

    status = client.get(f"{RESUMES}/{resume_id}/status").json()
    assert status["error_code"] == "llm_invalid_output"
    assert len(fake_llm.calls) == 3


def test_hallucinated_output_results_in_needs_review(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    answer = valid_llm_answer()
    answer["skills"]["frameworks"].append("Spring Boot")
    fake_llm.queue(answer)

    resume_id = upload(client, make_text_pdf()).json()["id"]

    assert client.get(f"{RESUMES}/{resume_id}/status").json()["processing_status"] == "needs_review"
    extraction = client.get(f"{RESUMES}/{resume_id}/profile").json()
    assert extraction["needs_review"] is True
    assert "Spring Boot" not in extraction["data"]["skills"]["frameworks"]
    assert extraction["warnings"]


def test_retry_is_refused_for_completed_or_unretryable_resumes(
    client: TestClient, fake_llm: FakeLLMProvider
) -> None:
    register(client)
    fake_llm.queue(valid_llm_answer())
    done = upload(client, make_text_pdf()).json()["id"]
    scanned = upload(client, make_image_pdf()).json()["id"]

    for resume_id in (done, scanned):
        response = client.post(f"{RESUMES}/{resume_id}/retry", headers=csrf_headers(client))
        assert response.status_code == 409


def test_retry_requires_csrf(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    fake_llm.queue(LLMTimeoutError("t"), LLMTimeoutError("t"), LLMTimeoutError("t"))
    resume_id = upload(client, make_text_pdf()).json()["id"]

    assert client.post(f"{RESUMES}/{resume_id}/retry").status_code == 403


# ------------------------------------------------------------------ list, download, delete
def test_list_returns_own_resumes_newest_first(client: TestClient, fake_llm: FakeLLMProvider) -> None:
    register(client)
    fake_llm.queue(valid_llm_answer(), valid_llm_answer())
    first = upload(client, make_text_pdf(), "first.pdf").json()["id"]
    second = upload(client, make_docx(), "second.docx", DOCX_MIME).json()["id"]

    body = client.get(RESUMES).json()

    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [second, first]
    assert body["items"][0]["is_profile_source"] is True
    assert body["items"][1]["is_profile_source"] is False


def test_download_streams_the_original_file_as_an_attachment(
    client: TestClient, fake_llm: FakeLLMProvider
) -> None:
    register(client)
    fake_llm.queue(valid_llm_answer())
    original = make_text_pdf()
    resume_id = upload(client, original, "Résumé Ada.pdf").json()["id"]

    response = client.get(f"{RESUMES}/{resume_id}/download")

    assert response.status_code == 200
    assert response.content == original
    assert response.headers["content-type"] == PDF_MIME
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "filename*=UTF-8''R%C3%A9sum%C3%A9%20Ada.pdf" in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_delete_removes_resume_file_extraction_and_profile_source(
    client: TestClient, db: Session, fake_llm: FakeLLMProvider, resume_storage: LocalFileStorage
) -> None:
    register(client)
    fake_llm.queue(valid_llm_answer())
    resume_id = upload(client, make_text_pdf()).json()["id"]

    assert client.delete(f"{RESUMES}/{resume_id}").status_code == 403  # CSRF required
    response = client.delete(f"{RESUMES}/{resume_id}", headers=csrf_headers(client))

    assert response.status_code == 204
    assert client.get(f"{RESUMES}/{resume_id}").status_code == 404
    assert _stored_files(resume_storage) == []
    assert db.scalar(select(func.count()).select_from(ResumeExtraction)) == 0
    profile = db.scalar(select(CandidateProfile))
    assert profile is not None and profile.source_resume_id is None


# ------------------------------------------------------------------ user isolation
def test_users_cannot_see_or_touch_each_others_resumes(make_client, fake_llm: FakeLLMProvider) -> None:  # type: ignore[no-untyped-def]
    alice, bob = make_client(), make_client()
    register(alice, email="alice@example.com")
    register(bob, email="bob@example.com")
    fake_llm.queue(valid_llm_answer())
    alice_resume = upload(alice, make_text_pdf()).json()["id"]

    assert bob.get(RESUMES).json() == {"items": [], "total": 0}
    for path in ("", "/status", "/profile", "/download"):
        response = bob.get(f"{RESUMES}/{alice_resume}{path}")
        assert response.status_code == 404, path
        assert "Ada" not in response.text
    assert bob.post(f"{RESUMES}/{alice_resume}/retry", headers=csrf_headers(bob)).status_code == 404
    assert bob.delete(f"{RESUMES}/{alice_resume}", headers=csrf_headers(bob)).status_code == 404

    # Alice still has everything.
    assert alice.get(f"{RESUMES}/{alice_resume}/download").status_code == 200


def test_unknown_resume_id_is_404_and_malformed_id_is_422(client: TestClient) -> None:
    register(client)
    assert client.get(f"{RESUMES}/{uuid.uuid4()}").status_code == 404
    assert client.get(f"{RESUMES}/../../etc/passwd").status_code == 404
    assert client.get(f"{RESUMES}/not-a-uuid/status").status_code == 422


def test_upload_policy_reports_limits(client: TestClient) -> None:
    register(client)
    policy = client.get(f"{RESUMES}/upload-policy").json()
    assert policy["accepted_extensions"] == [".pdf", ".docx"]
    assert policy["max_upload_bytes"] == 5 * 1024 * 1024
