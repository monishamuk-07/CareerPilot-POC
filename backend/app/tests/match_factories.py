"""Test helpers for job matching: a deterministic fake embedder, profiles, and jobs.

The fake embedder never loads a model or touches the network. It hashes each
word into one of 384 buckets, so texts that share words get similar vectors:
enough for realistic ranking tests, and identical on every run.
"""

import hashlib
import math
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.job_discovery.normalization import normalize_source_job
from app.models.job import Job, JobSourceListing
from app.models.types import EMBEDDING_DIMENSIONS
from app.models.user import User
from app.rag.embeddings import EmbeddingError
from app.schemas.profile import ProfileRead, ProfileUpdate
from app.services.profile_service import ProfileService
from app.tests.job_factories import source_job

FAKE_MODEL = "test/fake-hash-embedder"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
_TOKEN = re.compile(r"[a-z0-9+#]+")


class FakeEmbeddingProvider:
    def __init__(self, model_name: str = FAKE_MODEL) -> None:
        self._model_name = model_name
        self.calls: list[list[str]] = []
        self._failures: list[EmbeddingError] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return EMBEDDING_DIMENSIONS

    def fail_next(self, *errors: EmbeddingError) -> None:
        self._failures.extend(errors)

    @property
    def texts_embedded(self) -> int:
        return sum(len(call) for call in self.calls)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self._failures:
            raise self._failures.pop(0)
        return [self.vector(text) for text in texts]

    @staticmethod
    def vector(text: str) -> list[float]:
        values = [0.0] * EMBEDDING_DIMENSIONS
        for token in _TOKEN.findall(text.lower()):
            digest = int(hashlib.sha256(token.encode()).hexdigest(), 16)
            values[digest % EMBEDDING_DIMENSIONS] += 1.0
        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        if not any(values):
            values[0], norm = 1.0, 1.0
        return [value / norm for value in values]


def retryable_error() -> EmbeddingError:
    return EmbeddingError("embedding_model_unavailable", "The embedding model could not be loaded.", retryable=True)


def permanent_error() -> EmbeddingError:
    return EmbeddingError("embeddings_not_installed", "The embedding library is not installed.", retryable=False)


# --------------------------------------------------------------------------- profiles
BACKEND_PROFILE: dict[str, Any] = {
    "summary": {
        "headline": "Backend engineer building Python APIs",
        "summary": "Backend developer focused on Python, FastAPI and PostgreSQL services. Contact me at ada@example.com.",
    },
    "skills": {
        "programming_languages": ["Python", "SQL"],
        "frameworks": ["FastAPI", "Django"],
        "databases": ["Postgres"],
        "cloud_devops": ["Docker", "AWS"],
    },
    "work_experience": [
        {
            "company": "Example Payments",
            "job_title": "Backend Engineer",
            "start_date": "2020-01",
            "end_date": "2024-12",
            "responsibilities": ["Built REST APIs in Python and FastAPI", "Ran PostgreSQL on AWS"],
            "technologies": ["Python", "FastAPI", "PostgreSQL", "Docker"],
        }
    ],
}


def user(db: Session, email: str = "ada@example.com") -> User:
    account = User(email=email, full_name="Ada Lovelace", hashed_password="not-a-real-hash")
    db.add(account)
    db.commit()
    return account


def set_profile(db: Session, account: User, data: dict[str, Any] | None = None) -> None:
    ProfileService(db).update_profile(account, ProfileUpdate.model_validate(data or BACKEND_PROFILE))


def profile_read(**sections: Any) -> ProfileRead:
    """A ProfileRead with only the given section values set (everything else empty)."""
    def field(value: Any) -> dict[str, Any]:
        return {"value": value, "source": "user", "ai_value": value}

    personal = {name: field(None) for name in ("full_name", "email", "phone", "location", "linkedin_url", "github_url", "portfolio_url")}
    skills = {name: field([]) for name in ("programming_languages", "frameworks", "ai_ml", "databases", "cloud_devops", "tools_platforms", "other")}
    skills.update({name: field(value) for name, value in sections.pop("skills", {}).items()})
    summary = {"headline": field(sections.pop("headline", None)), "summary": field(sections.pop("summary", None))}
    return ProfileRead.model_validate(
        {
            "schema_version": "1.0", "has_profile": True, "source_resume": None, "review_required": False,
            "warnings": [], "personal": personal, "summary": summary, "total_experience": None, "skills": skills,
            "work_experience": field(sections.pop("work_experience", [])), "education": field([]),
            "projects": field(sections.pop("projects", [])), "certifications": field([]), "achievements": field([]),
            "updated_at": None,
        }
    )


# --------------------------------------------------------------------------- jobs
FRONTEND_DESCRIPTION = (
    "<h3>What you'll do</h3><ul><li>Build accessible interfaces with React and TypeScript</li>"
    "<li>Work with designers in Figma</li></ul><h3>Requirements</h3>"
    "<ul><li>3+ years of experience with React</li><li>Strong CSS skills</li></ul>"
)
NURSE_DESCRIPTION = (
    "<p>Provide patient care on a busy hospital ward, administer medication and keep accurate records. "
    "Registered nurse licence required.</p>"
)


def seed_job(db: Session, index: int = 1, *, owner: User | None = None, **overrides: Any) -> Job:
    """Store one job as ingestion (or the manual-job endpoint) would."""
    listing = source_job(
        source_job_id=f"match-{index}-{uuid.uuid4().hex[:6]}",
        source_url=None,
        application_url=None,
        **overrides,
    )
    item = normalize_source_job(listing)
    job = Job(**item.column_values(), owner_user_id=None, last_seen_at=NOW)
    if owner is not None:
        job.owner_user_id = owner.id
        job.source = "manual"
    db.add(job)
    db.flush()
    db.add(
        JobSourceListing(
            job_id=job.id, source=job.source, source_job_id=item.source_job_id, source_feed=item.feed,
            source_url=None, application_url=None, payload_hash=item.payload_hash, match_method="new",
            is_active=True, first_seen_at=NOW, last_seen_at=NOW,
        )
    )
    db.commit()
    return job
