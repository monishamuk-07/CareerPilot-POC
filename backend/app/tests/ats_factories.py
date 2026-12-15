"""Test data for the ATS analyzer: resumes stored as the Phase 3 pipeline stores them, and job descriptions.

Resumes are inserted directly (text + extraction), so tests do not depend on the
upload pipeline or on any LLM.
"""

import hashlib
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.ats.resume_facts import ResumeFacts, build_resume_facts
from app.models.resume import Resume, ResumeStatus
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User
from app.parsers.text_cleaning import clean_text
from app.schemas.resume_extraction import (
    EXTRACTION_SCHEMA_VERSION,
    CandidateProfileData,
    LLMResumeExtraction,
    PersonalInfo,
    ProfessionalSummary,
)
from app.tests.resume_factories import SAMPLE_RESUME_TEXT, valid_llm_answer

TODAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

JD_TEXT = """Senior Backend Engineer
Acme Health is building a SaaS platform for clinics.
What you'll do:
- Design and build scalable REST APIs for patient scheduling
- Own data pipelines that process millions of HIPAA-regulated records
- Mentor engineers and review code
Requirements:
- 5+ years of experience in backend development
- Strong Python and PostgreSQL skills
- Experience with Docker and Kubernetes (K8s)
- Bachelor's degree in Computer Science or equivalent experience
- Knowledge of HIPAA compliance
Nice to have:
- Experience with Kafka or AWS
- Master's degree is a plus
"""

UNSTRUCTURED_JD = (
    "We are a small product studio looking for a developer to join our team in Lisbon. You will work on our "
    "customer portal, which is written in TypeScript with React on the frontend and Node.js services behind it. "
    "Day to day you will ship features, fix bugs and talk to customers about what they need. We care about "
    "clear communication and steady, well-tested work more than anything else."
)


def profile_data(answer: dict[str, Any] | None = None, *, full_name: str | None = "Ada Lovelace") -> CandidateProfileData:
    extraction = LLMResumeExtraction.model_validate(answer if answer is not None else valid_llm_answer())
    return CandidateProfileData(
        personal=PersonalInfo(full_name=full_name or extraction.full_name),
        summary=ProfessionalSummary(headline=extraction.headline, summary=extraction.summary),
        skills=extraction.skills,
        work_experience=extraction.work_experience,
        education=extraction.education,
        projects=extraction.projects,
        certifications=extraction.certifications,
        achievements=extraction.achievements,
    )


def facts(text: str = SAMPLE_RESUME_TEXT, *, data: CandidateProfileData | None = None, extraction: bool = True,
          page_count: int | None = 1) -> ResumeFacts:
    return build_resume_facts(
        clean_text(text), (data or profile_data()) if extraction else None, page_count=page_count
    )


def store_resume(
    db: Session,
    owner: User,
    *,
    text: str = SAMPLE_RESUME_TEXT,
    status: str = ResumeStatus.COMPLETED.value,
    error_code: str | None = None,
    extraction: CandidateProfileData | None | bool = True,
    filename: str = "ada-resume.pdf",
) -> Resume:
    cleaned = clean_text(text) if text else None
    resume = Resume(
        user_id=owner.id,
        original_filename=filename,
        storage_key=f"test/{uuid.uuid4().hex}",
        file_type="pdf",
        mime_type="application/pdf",
        file_size=2048,
        sha256=hashlib.sha256((text or "").encode()).hexdigest(),
        page_count=1,
        extracted_text=cleaned,
        extracted_char_count=len(cleaned) if cleaned else None,
        processing_status=status,
        error_code=error_code,
    )
    db.add(resume)
    db.flush()
    if extraction is not False and extraction is not None:
        data = extraction if isinstance(extraction, CandidateProfileData) else profile_data()
        db.add(ResumeExtraction(
            resume_id=resume.id, user_id=owner.id, schema_version=EXTRACTION_SCHEMA_VERSION,
            data=data.model_dump(mode="json"), warnings=[], needs_review=False, llm_provider="fake",
            llm_model="fake-model",
        ))
    db.commit()
    return resume
