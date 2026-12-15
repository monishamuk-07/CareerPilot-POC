"""ATS analyzer API: authentication, ownership, validation, background flow, history, staleness, retry, report."""

import io
from uuid import UUID
from collections.abc import Callable
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm.base import LLMTimeoutError
from app.models.ats_analysis import AtsAnalysis, AtsKeywordResult, AtsRecommendation, AtsScoreComponent
from app.models.job import Job
from app.models.resume import ResumeStatus
from app.models.user import User
from app.services.ats_runtime import AtsRuntime
from app.tests.ats_factories import JD_TEXT, store_resume
from app.tests.fakes import LLMSwitch
from app.tests.helpers import csrf_headers, register
from app.tests.match_factories import seed_job

ATS = "/api/v1/ats"
ZERO = "00000000-0000-0000-0000-000000000000"


def _account(make_client: Callable[[], TestClient], db: Session, email: str = "ada@example.com") -> tuple[TestClient, User]:
    client = make_client()
    assert register(client, email=email).status_code == 201
    account = db.scalar(select(User).where(User.email == email))
    assert account is not None
    return client, account


def _analyze(client: TestClient, expected: int = 202, **body: Any) -> dict[str, Any]:
    response = client.post(f"{ATS}/analyze", json=body, headers=csrf_headers(client))
    assert response.status_code == expected, response.text
    return response.json()


def _custom(resume_id: Any, **extra: Any) -> dict[str, Any]:
    return {"resume_id": str(resume_id), "job_description": JD_TEXT, **extra}


@pytest.fixture
def ada(make_client: Callable[[], TestClient], db: Session) -> tuple[TestClient, User]:
    return _account(make_client, db)


# --------------------------------------------------------------------------- authentication and CSRF
@pytest.mark.parametrize(
    ("method", "path"),
    [("post", f"{ATS}/analyze"), ("get", f"{ATS}/analyses"), ("get", f"{ATS}/analyses/{ZERO}"),
     ("get", f"{ATS}/analyses/{ZERO}/report"), ("post", f"{ATS}/analyses/{ZERO}/retry"),
     ("post", f"{ATS}/analyses/{ZERO}/rerun"), ("delete", f"{ATS}/analyses/{ZERO}")],
)
def test_every_endpoint_requires_sign_in(client: TestClient, method: str, path: str) -> None:
    assert getattr(client, method)(path).status_code == 401


@pytest.mark.parametrize(("method", "path"), [("post", f"{ATS}/analyze"), ("post", f"{ATS}/analyses/{ZERO}/retry"),
                                              ("post", f"{ATS}/analyses/{ZERO}/rerun"), ("delete", f"{ATS}/analyses/{ZERO}")])
def test_state_changes_require_the_csrf_token(ada: tuple[TestClient, User], method: str, path: str) -> None:
    client, _ = ada
    assert getattr(client, method)(path).status_code == 403


# --------------------------------------------------------------------------- analysis flows
def test_custom_job_description_analysis(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account)
    accepted = _analyze(client, **_custom(resume.id, company_name="Acme Health"))
    assert accepted["created"] is True and accepted["mode"] == "inline"
    analysis_id = accepted["analysis"]["id"]

    detail = client.get(f"{ATS}/analyses/{analysis_id}").json()
    assert detail["status"] == "succeeded"
    assert detail["source_type"] == "custom" and detail["job_title"] == "Senior Backend Engineer"
    assert detail["company_name"] == "Acme Health" and detail["resume_filename"] == "ada-resume.pdf"
    assert 0 <= detail["overall_score"] <= 100 and detail["label"] in {"strong", "good", "fair", "low"}
    assert [c["name"] for c in detail["components"]] == ["keywords", "skills", "experience", "relevance", "structure"]
    assert sum(c["weight"] for c in detail["components"]) == pytest.approx(1.0)
    assert all(c["explanation"] for c in detail["components"])
    assert set(detail["missing_keywords"]) == {"HIPAA"}  # "Kafka or AWS": AWS is present, so the group is met
    assert detail["requirements"]["alternatives"] == [["Apache Kafka", "AWS"]]
    assert "Python" in detail["matched_keywords"]
    assert detail["keyword_basis"] == "required"
    assert {row["skill"]: row["evidence"] for row in detail["skills"]["rows"]}["Docker"] == "listed"
    assert detail["experience"]["years"]["fit"] == "meets"
    assert detail["experience"]["education"]["status"] == "meets"
    assert len(detail["responsibilities"]) == 3
    assert {check["id"] for check in detail["structure_checks"]} >= {"contact_info", "skills_section", "date_consistency"}
    assert detail["recommendations"] and all(rec["origin"] == "rule" for rec in detail["recommendations"])
    assert detail["requirements"]["required_skills"] == ["Python", "PostgreSQL", "Docker", "Kubernetes"]
    assert detail["ai"]["status"] == "disabled" and detail["text_only"] is False
    assert detail["is_stale"] is False and detail["can_retry"] is False
    assert "not the score of any employer" in detail["formula"]["description"]
    assert any("not the score of any employer" in item for item in detail["limitations"])
    body = str(detail)
    assert "ada@example.com" not in body and "7946" not in body  # contact details are never returned


def test_existing_job_analysis(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account)
    job = seed_job(db, 1)
    accepted = _analyze(client, resume_id=str(resume.id), job_id=str(job.id))
    detail = client.get(f"{ATS}/analyses/{accepted['analysis']['id']}").json()
    assert detail["status"] == "succeeded" and detail["source_type"] == "job"
    assert detail["job_id"] == str(job.id) and detail["job_title"] == "Senior Backend Engineer"
    assert "Python" in detail["matched_keywords"]
    stored = db.scalar(select(AtsAnalysis).where(AtsAnalysis.id == UUID(accepted["analysis"]["id"])))
    assert stored is not None and stored.job_description is None  # a stored job's text is not copied


def test_text_only_resume_is_analysed_with_a_limitation(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account, status=ResumeStatus.FAILED.value, error_code="llm_not_configured",
                          extraction=False)
    detail = client.get(f"{ATS}/analyses/{_analyze(client, **_custom(resume.id))['analysis']['id']}").json()
    assert detail["status"] == "succeeded" and detail["text_only"] is True
    assert detail["experience"]["years"]["status"] == "unknown"
    assert any("no AI extraction" in item for item in detail["limitations"])


# --------------------------------------------------------------------------- validation
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"job_description": JD_TEXT},
        {"resume_id": "not-a-uuid", "job_description": JD_TEXT},
        {"resume_id": ZERO},  # neither a job nor a description
        {"resume_id": ZERO, "job_id": ZERO, "job_description": JD_TEXT},  # both
        {"resume_id": ZERO, "job_id": ZERO, "job_title": "Engineer"},
        {"resume_id": ZERO, "job_description": JD_TEXT, "extra": True},
    ],
)
def test_malformed_requests_are_rejected(ada: tuple[TestClient, User], body: dict[str, Any]) -> None:
    client, _ = ada
    response = client.post(f"{ATS}/analyze", json=body, headers=csrf_headers(client))
    assert response.status_code == 422
    assert JD_TEXT[:40] not in response.text  # rejected input is not echoed


@pytest.mark.parametrize(
    ("description", "message"),
    [("Python developer.", "too short"), ("   ", "Paste the job description"), ("12345 " * 100, "does not look like"),
     ("word " * 6100, "at most")],
)
def test_bad_job_descriptions_are_rejected(ada: tuple[TestClient, User], db: Session, description: str,
                                           message: str) -> None:
    client, account = ada
    resume = store_resume(db, account)
    response = client.post(f"{ATS}/analyze", json={"resume_id": str(resume.id), "job_description": description},
                           headers=csrf_headers(client))
    assert response.status_code == 422 and message in response.json()["detail"]


def test_oversized_bodies_are_rejected_early(ada: tuple[TestClient, User]) -> None:
    client, _ = ada
    huge = "a " * (get_settings().ats_jd_max_chars * 8)
    response = client.post(f"{ATS}/analyze", json={"resume_id": ZERO, "job_description": huge},
                           headers=csrf_headers(client))
    assert response.status_code == 413


@pytest.mark.parametrize(
    ("status", "code", "extraction", "message"),
    [
        (ResumeStatus.UPLOADED.value, None, False, "still being processed"),
        (ResumeStatus.PROCESSING.value, None, False, "still being processed"),
        (ResumeStatus.FAILED.value, "scanned_document", False, "scanned or image-only"),
        (ResumeStatus.FAILED.value, "extraction_failed", False, "could not be read"),
    ],
)
def test_resumes_that_cannot_be_analysed(ada: tuple[TestClient, User], db: Session, status: str, code: str | None,
                                         extraction: bool, message: str) -> None:
    client, account = ada
    text = "" if code == "scanned_document" else "Ada Lovelace\nSKILLS\nPython"
    resume = store_resume(db, account, text=text, status=status, error_code=code, extraction=extraction)
    response = client.post(f"{ATS}/analyze", json=_custom(resume.id), headers=csrf_headers(client))
    assert response.status_code == 409 and message in response.json()["detail"]
    assert db.scalar(select(func.count()).select_from(AtsAnalysis)) == 0


def test_description_without_requirements_fails_with_a_clear_code(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account)
    vague = ("We are a friendly team in a sunny office. We value kindness and curiosity, and we want people who "
             "enjoy learning new things together with colleagues every day of the week. Apply today, we would love "
             "to hear from you and tell you more about the company and our history.")
    detail = client.get(f"{ATS}/analyses/{_analyze(client, **_custom(resume.id, job_description=vague))['analysis']['id']}").json()
    assert (detail["status"], detail["error_code"]) == ("failed", "jd_no_requirements")
    assert detail["can_retry"] is False


# --------------------------------------------------------------------------- ownership and visibility
def test_other_users_resumes_jobs_and_analyses_are_invisible(
    make_client: Callable[[], TestClient], db: Session
) -> None:
    ada_client, ada_account = _account(make_client, db)
    bob_client, bob_account = _account(make_client, db, "bob@example.com")
    ada_resume = store_resume(db, ada_account)
    bob_resume = store_resume(db, bob_account, filename="bob.pdf")
    ada_private_job = seed_job(db, 7, owner=ada_account, title="Ada's private job")

    # Bob cannot use Ada's resume or Ada's manual job.
    response = bob_client.post(f"{ATS}/analyze", json=_custom(ada_resume.id), headers=csrf_headers(bob_client))
    assert response.status_code == 404 and response.json()["detail"] == "Resume not found"
    response = bob_client.post(f"{ATS}/analyze", json={"resume_id": str(bob_resume.id), "job_id": str(ada_private_job.id)},
                               headers=csrf_headers(bob_client))
    assert response.status_code == 404 and response.json()["detail"] == "Job not found"

    # Ada can use her own manual job; Bob cannot see, export, retry, re-run, or delete her analysis.
    ada_id = _analyze(ada_client, resume_id=str(ada_resume.id), job_id=str(ada_private_job.id))["analysis"]["id"]
    for method, path in [("get", f"{ATS}/analyses/{ada_id}"), ("get", f"{ATS}/analyses/{ada_id}/report")]:
        assert getattr(bob_client, method)(path).status_code == 404
    for method, path in [("post", f"{ATS}/analyses/{ada_id}/retry"), ("post", f"{ATS}/analyses/{ada_id}/rerun"),
                         ("delete", f"{ATS}/analyses/{ada_id}")]:
        assert getattr(bob_client, method)(path, headers=csrf_headers(bob_client)).status_code == 404
    assert bob_client.get(f"{ATS}/analyses").json()["total"] == 0
    assert bob_client.get(f"{ATS}/analyses", params={"resume_id": str(ada_resume.id)}).json()["total"] == 0
    assert ada_client.get(f"{ATS}/analyses/{ada_id}").json()["status"] == "succeeded"


# --------------------------------------------------------------------------- history, idempotency, limits
def test_history_is_paginated_newest_first_and_filterable(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    first = store_resume(db, account)
    second = store_resume(db, account, filename="second.pdf")
    ids = [_analyze(client, **_custom(first.id))["analysis"]["id"],
           _analyze(client, **_custom(second.id))["analysis"]["id"],
           _analyze(client, **_custom(first.id))["analysis"]["id"]]  # repeated analysis: a new history entry
    page = client.get(f"{ATS}/analyses", params={"page_size": 2}).json()
    assert (page["total"], page["total_pages"], len(page["items"])) == (3, 2, 2)
    assert {item["id"] for item in page["items"]} | {client.get(f"{ATS}/analyses", params={"page_size": 2, "page": 2}).json()["items"][0]["id"]} == set(ids)
    only_first = client.get(f"{ATS}/analyses", params={"resume_id": str(first.id)}).json()
    assert only_first["total"] == 2
    assert client.get(f"{ATS}/analyses", params={"status": "failed"}).json()["total"] == 0
    assert client.get(f"{ATS}/analyses", params={"page_size": 0}).status_code == 422
    assert client.get(f"{ATS}/analyses", params={"unknown": 1}).status_code == 422


def test_identical_request_while_active_returns_the_same_analysis(
    ada: tuple[TestClient, User], db: Session, ats_runtime: AtsRuntime
) -> None:
    client, account = ada
    resume = store_resume(db, account)
    accepted = _analyze(client, **_custom(resume.id))
    analysis = db.get(AtsAnalysis, UUID(accepted["analysis"]["id"]))
    assert analysis is not None
    analysis.status = "queued"  # as if the worker had not picked it up yet
    db.commit()
    again = _analyze(client, **_custom(resume.id))
    assert again["created"] is False and again["analysis"]["id"] == accepted["analysis"]["id"]


def test_too_many_active_analyses_are_refused(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resumes = [store_resume(db, account, filename=f"r{i}.pdf") for i in range(4)]
    for resume in resumes[:3]:
        analysis_id = _analyze(client, **_custom(resume.id))["analysis"]["id"]
        row = db.get(AtsAnalysis, UUID(analysis_id))
        assert row is not None
        row.status = "running"
        db.commit()
    response = client.post(f"{ATS}/analyze", json=_custom(resumes[3].id), headers=csrf_headers(client))
    assert response.status_code == 429


# --------------------------------------------------------------------------- staleness, retry, re-run, delete
def test_changes_make_an_analysis_outdated(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account)
    job = seed_job(db, 1)
    analysis_id = _analyze(client, resume_id=str(resume.id), job_id=str(job.id))["analysis"]["id"]
    assert client.get(f"{ATS}/analyses/{analysis_id}").json()["is_stale"] is False

    stored_job = db.get(Job, job.id)
    assert stored_job is not None
    stored_job.description += "\n- Experience with Terraform"
    db.commit()
    assert client.get(f"{ATS}/analyses/{analysis_id}").json()["stale_reasons"] == ["job_changed"]

    resume.extracted_text = (resume.extracted_text or "") + "\nNew line"
    db.commit()
    listing = client.get(f"{ATS}/analyses").json()["items"][0]
    assert listing["stale_reasons"] == ["resume_changed", "job_changed"]

    db.delete(stored_job)
    db.commit()
    detail = client.get(f"{ATS}/analyses/{analysis_id}").json()
    assert detail["job_id"] is None and "job_removed" in detail["stale_reasons"]
    assert detail["job_title"] == "Senior Backend Engineer"  # the history keeps the title


def test_scoring_changes_make_an_analysis_outdated(ada: tuple[TestClient, User], db: Session,
                                                   ats_runtime: AtsRuntime) -> None:
    client, account = ada
    analysis_id = _analyze(client, **_custom(store_resume(db, account).id))["analysis"]["id"]
    ats_runtime.settings = get_settings().model_copy(update={"ats_weight_keywords": 0.4, "ats_weight_structure": 0.0})
    assert client.get(f"{ATS}/analyses/{analysis_id}").json()["stale_reasons"] == ["scoring_changed"]


def test_rerun_creates_a_new_history_entry(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    first_id = _analyze(client, **_custom(store_resume(db, account).id))["analysis"]["id"]
    rerun = client.post(f"{ATS}/analyses/{first_id}/rerun", headers=csrf_headers(client))
    assert rerun.status_code == 202 and rerun.json()["created"] is True
    second_id = rerun.json()["analysis"]["id"]
    assert second_id != first_id
    assert client.get(f"{ATS}/analyses").json()["total"] == 2
    assert client.get(f"{ATS}/analyses/{second_id}").json()["status"] == "succeeded"


def test_failed_analysis_can_be_retried_in_place(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    analysis_id = _analyze(client, **_custom(store_resume(db, account).id))["analysis"]["id"]
    row = db.get(AtsAnalysis, UUID(analysis_id))
    assert row is not None
    row.status, row.error_code, row.error_message = "failed", "internal_error", "Server error."
    db.commit()
    summary = client.get(f"{ATS}/analyses/{analysis_id}").json()
    assert summary["can_retry"] is True
    retried = client.post(f"{ATS}/analyses/{analysis_id}/retry", headers=csrf_headers(client))
    assert retried.status_code == 202 and retried.json()["analysis"]["id"] == analysis_id
    detail = client.get(f"{ATS}/analyses/{analysis_id}").json()
    assert detail["status"] == "succeeded" and detail["error_code"] is None and detail["attempts"] == 2
    # Results are replaced, not duplicated.
    assert db.scalar(select(func.count()).select_from(AtsScoreComponent).where(
        AtsScoreComponent.analysis_id == row.id)) == 5
    # A succeeded analysis cannot be retried; a permanent failure cannot either.
    assert client.post(f"{ATS}/analyses/{analysis_id}/retry", headers=csrf_headers(client)).status_code == 409
    db.refresh(row)
    row.status, row.error_code = "failed", "resume_scanned"
    db.commit()
    assert client.post(f"{ATS}/analyses/{analysis_id}/retry", headers=csrf_headers(client)).status_code == 409


def test_delete_removes_the_analysis_and_its_results(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    analysis_id = _analyze(client, **_custom(store_resume(db, account).id))["analysis"]["id"]
    assert db.scalar(select(func.count()).select_from(AtsKeywordResult)) > 0
    assert client.delete(f"{ATS}/analyses/{analysis_id}", headers=csrf_headers(client)).status_code == 204
    assert client.get(f"{ATS}/analyses/{analysis_id}").status_code == 404
    for model in (AtsScoreComponent, AtsKeywordResult, AtsRecommendation):
        assert db.scalar(select(func.count()).select_from(model)) == 0


def test_deleting_the_resume_deletes_its_analyses(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account)
    _analyze(client, **_custom(resume.id))
    db.delete(resume)
    db.commit()
    assert db.scalar(select(func.count()).select_from(AtsAnalysis)) == 0
    assert db.scalar(select(func.count()).select_from(AtsScoreComponent)) == 0


# --------------------------------------------------------------------------- report
def test_report_is_a_pdf_without_contact_details(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    analysis_id = _analyze(client, **_custom(store_resume(db, account).id))["analysis"]["id"]
    response = client.get(f"{ATS}/analyses/{analysis_id}/report")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith('attachment; filename="ats-report-')
    assert response.headers["cache-control"] == "no-store"
    text = "".join(page.get_text() for page in pymupdf.open(stream=io.BytesIO(response.content), filetype="pdf"))
    assert "ATS compatibility report" in text and "Senior Backend Engineer" in text
    assert "HIPAA" in text and "Important limitations" in text
    assert "ada@example.com" not in text and "7946" not in text


def test_report_needs_a_finished_analysis(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    analysis_id = _analyze(client, **_custom(store_resume(db, account).id))["analysis"]["id"]
    row = db.get(AtsAnalysis, UUID(analysis_id))
    assert row is not None
    row.status = "failed"
    db.commit()
    assert client.get(f"{ATS}/analyses/{analysis_id}/report").status_code == 409


# --------------------------------------------------------------------------- AI integration (fake provider)
def test_ai_suggestions_and_enrichment_are_validated_and_stored(
    ada: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch
) -> None:
    client, account = ada
    provider = ats_llm.install(
        {"skills": [], "domain_terms": [], "responsibilities": []},
        {"suggestions": [
            {"category": "experience", "current_content": "Mentored 4 junior engineers.",
             "issue": "Bullet does not show outcome", "suggestion": "Describe what the 4 engineers achieved.",
             "reason": "Shows leadership impact", "related_requirement": "Mentor engineers and review code",
             "requires_user_verification": False},
            {"category": "keywords", "current_content": None, "issue": "No HIPAA",
             "suggestion": "Say you led HIPAA audits for 12 hospitals.", "reason": "Keyword",
             "related_requirement": "Knowledge of HIPAA compliance", "requires_user_verification": False},
        ]},
    )
    detail = client.get(f"{ATS}/analyses/{_analyze(client, **_custom(store_resume(db, account).id))['analysis']['id']}").json()
    assert detail["ai"]["status"] == "succeeded"
    assert detail["ai"]["suggestions"]["accepted"] == 1 and detail["ai"]["suggestions"]["rejected"] == 1
    ai_recs = [rec for rec in detail["recommendations"] if rec["origin"] == "ai"]
    assert [rec["suggestion"] for rec in ai_recs] == ["Describe what the 4 engineers achieved."]
    assert "12 hospitals" not in str(detail)  # invented metric rejected
    assert any("AI suggestions can be wrong" in item for item in detail["limitations"])
    assert "ada@example.com" not in provider.sent_text and "Ada Lovelace" not in provider.sent_text


def test_ai_failure_does_not_fail_the_analysis(ada: tuple[TestClient, User], db: Session, ats_llm: LLMSwitch) -> None:
    client, account = ada
    ats_llm.install(*([LLMTimeoutError("slow")] * 10))
    detail = client.get(f"{ATS}/analyses/{_analyze(client, **_custom(store_resume(db, account).id))['analysis']['id']}").json()
    assert detail["status"] == "succeeded" and detail["ai"]["status"] == "failed"
    assert detail["ai"]["suggestions"]["code"] == "llm_timeout"
    assert detail["recommendations"] and all(rec["origin"] == "rule" for rec in detail["recommendations"])


def test_rate_limit_on_analysis_requests(ada: tuple[TestClient, User], db: Session) -> None:
    client, account = ada
    resume = store_resume(db, account)
    statuses = [client.post(f"{ATS}/analyze", json=_custom(resume.id), headers=csrf_headers(client)).status_code
                for _ in range(21)]
    assert statuses[:20] == [202] * 20 and statuses[20] == 429
