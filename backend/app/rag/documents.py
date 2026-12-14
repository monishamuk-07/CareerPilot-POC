"""Turn jobs and candidate profiles into the text that is embedded.

* Only content relevant to the work is used. A candidate's name, email, phone,
  location, and links are never included, and any contact details that appear
  inside free text are replaced with placeholders first.
* Long text is split into chunks the model can read in full (MiniLM reads about
  256 word pieces), each chunk is embedded, and the vectors are averaged.
* ``fingerprint`` hashes the chunks together with the model name, so a stored
  embedding is reused only for exactly the same input and model.
"""

import hashlib
import json
from collections.abc import Iterable, Sequence
from typing import Any

from app.models.job import Job
from app.parsers.contact_details import redact_contact_details
from app.schemas.profile import ProfileRead
from app.schemas.resume_extraction import SKILL_CATEGORIES

CHUNK_WORDS = 150
MAX_JOB_CHUNKS = 8
MAX_PROFILE_CHUNKS = 10
MAX_JOB_DESCRIPTION_CHARS = 8_000


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def chunk_text(sections: Iterable[str], *, max_chunks: int, chunk_words: int = CHUNK_WORDS) -> list[str]:
    """Pack sections into chunks of at most ``chunk_words`` words, in order.

    A section longer than one chunk is split on word boundaries. Text beyond
    ``max_chunks`` chunks is not embedded (documented limitation).
    """
    chunks: list[str] = []
    current: list[str] = []
    for section in sections:
        words = _clean(section).split()
        while words:
            room = chunk_words - len(current)
            if room <= 0:
                chunks.append(" ".join(current))
                current = []
                continue
            current.extend(words[:room])
            words = words[room:]
        if len(chunks) >= max_chunks:
            break
    if current and len(chunks) < max_chunks:
        chunks.append(" ".join(current))
    return chunks[:max_chunks]


def fingerprint(model_name: str, chunks: Sequence[str], extra: Any = None) -> str:
    payload = json.dumps({"model": model_name, "chunks": list(chunks), "extra": extra}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- jobs
def job_chunks(job: Job) -> list[str]:
    sections: list[str] = [f"Job title: {job.title}"]
    if job.required_skills:
        sections.append("Required skills: " + ", ".join(job.required_skills))
    if job.preferred_skills:
        sections.append("Preferred skills: " + ", ".join(job.preferred_skills))
    other = [skill for skill in job.skills or [] if skill not in set(job.required_skills or []) | set(job.preferred_skills or [])]
    if other:
        sections.append("Skills mentioned: " + ", ".join(other))
    if job.responsibilities:
        sections.append("Responsibilities: " + " ".join(job.responsibilities))
    if job.description:
        sections.append(job.description[:MAX_JOB_DESCRIPTION_CHARS])
    return chunk_text(sections, max_chunks=MAX_JOB_CHUNKS)


def job_match_inputs(job: Job) -> dict[str, Any]:
    """Everything apart from the text that scoring reads from a job (part of its fingerprint)."""
    return {
        "required_skills": list(job.required_skills or []),
        "preferred_skills": list(job.preferred_skills or []),
        "skills": list(job.skills or []),
        "experience_min": job.experience_min,
        "experience_max": job.experience_max,
    }


def job_fingerprint(job: Job, model_name: str) -> str:
    return fingerprint(model_name, job_chunks(job), job_match_inputs(job))


# --------------------------------------------------------------------------- candidates
def _redacted(text: str | None) -> str:
    return redact_contact_details(_clean(text)) if text else ""


def profile_chunks(profile: ProfileRead) -> list[str]:
    """Work-relevant profile text. Personal details and employer/school names are left out."""
    sections: list[str] = []
    headline = _redacted(profile.summary.headline.value)
    if headline:
        sections.append(f"Headline: {headline}")
    summary = _redacted(profile.summary.summary.value)
    if summary:
        sections.append(f"Summary: {summary}")

    skills: list[str] = []
    for category in SKILL_CATEGORIES:
        skills.extend(getattr(profile.skills, category).value or [])
    if skills:
        sections.append("Skills: " + ", ".join(skills))

    for entry in profile.work_experience.value:
        parts = [part for part in (entry.job_title,) if part]
        if entry.technologies:
            parts.append("Technologies: " + ", ".join(entry.technologies))
        parts.extend(_redacted(item) for item in entry.responsibilities)
        parts.extend(_redacted(item) for item in entry.achievements)
        if parts:
            sections.append("Experience: " + " ".join(parts))

    for project in profile.projects.value:
        parts = [part for part in (project.name, _redacted(project.description)) if part]
        if project.technologies:
            parts.append("Technologies: " + ", ".join(project.technologies))
        parts.extend(_redacted(item) for item in project.contributions)
        if parts:
            sections.append("Project: " + " ".join(parts))

    for education in profile.education.value:
        parts = [part for part in (education.degree, education.specialization) if part]
        if parts:
            sections.append("Education: " + " ".join(parts))

    certifications = [item.name for item in profile.certifications.value if item.name]
    if certifications:
        sections.append("Certifications: " + ", ".join(certifications))
    return chunk_text(sections, max_chunks=MAX_PROFILE_CHUNKS)
