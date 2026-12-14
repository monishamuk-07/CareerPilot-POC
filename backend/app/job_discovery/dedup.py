"""Duplicate detection rules (pure functions; the database lookups live in the ingestion service).

Layers, from strongest to weakest evidence:

1. Same source and source job id: the same listing (handled by a unique constraint).
2. Same canonical employer URL, unless the company names disagree.
3. Same normalised company, title, and location, AND matching description text,
   AND no conflicting attribute (employment type, workplace, country, salary,
   experience). Company + title alone is never enough: one employer often has
   several openings with the same title.

Listings from the same ATS feed (one Greenhouse board, one Lever site) are never
merged with each other: the employer published them as separate postings.
"""

from typing import Protocol

from app.job_discovery.normalization import fingerprint_tokens

MIN_TOKENS_FOR_CONTENT_MATCH = 25
CONTAINMENT_THRESHOLD = 0.8
SHINGLE_SIZE = 3


class Comparable(Protocol):
    company_normalized: str | None
    employment_type: str
    workplace_type: str
    country: str | None
    experience_min: int | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_interval: str | None
    description: str


def shingles(tokens: list[str], size: int = SHINGLE_SIZE) -> set[tuple[str, ...]]:
    if len(tokens) < size:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[index: index + size]) for index in range(len(tokens) - size + 1)}


def containment(first: str, second: str) -> float:
    """Share of the shorter text's word triples that also appear in the longer text."""
    a, b = fingerprint_tokens(first), fingerprint_tokens(second)
    if len(a) > len(b):
        a, b = b, a
    short, long = shingles(a), shingles(b)
    if not short:
        return 0.0
    return len(short & long) / len(short)


def descriptions_match(first: str, second: str) -> bool:
    """True when both descriptions say substantially the same thing.

    A snippet (Adzuna, Jooble) matches the full text it was cut from. Short or
    empty descriptions never match: there is not enough evidence.
    """
    a, b = fingerprint_tokens(first), fingerprint_tokens(second)
    if min(len(a), len(b)) < MIN_TOKENS_FOR_CONTENT_MATCH:
        return False
    if a == b:
        return True
    return containment(first, second) >= CONTAINMENT_THRESHOLD


def companies_compatible(first: str | None, second: str | None) -> bool:
    return not (first and second and first != second)


def _both_known_and_different(first: str | None, second: str | None, unknown: str = "unknown") -> bool:
    return bool(first and second and first != unknown and second != unknown and first != second)


def conflicting_attributes(existing: Comparable, candidate: Comparable) -> bool:
    """True when stated facts show the two listings are different jobs."""
    if not companies_compatible(existing.company_normalized, candidate.company_normalized):
        return True
    if _both_known_and_different(existing.employment_type, candidate.employment_type):
        return True
    if _both_known_and_different(existing.workplace_type, candidate.workplace_type):
        return True
    if _both_known_and_different(existing.country, candidate.country):
        return True
    if (
        existing.experience_min is not None
        and candidate.experience_min is not None
        and existing.experience_min != candidate.experience_min
    ):
        return True
    return _salaries_conflict(existing, candidate)


def _salaries_conflict(existing: Comparable, candidate: Comparable) -> bool:
    if existing.salary_currency != candidate.salary_currency or existing.salary_interval != candidate.salary_interval:
        return False  # not comparable, so no evidence either way
    a_low, a_high = existing.salary_min, existing.salary_max
    b_low, b_high = candidate.salary_min, candidate.salary_max
    if None in (a_low or a_high, b_low or b_high):
        return False
    a_low, a_high = a_low if a_low is not None else a_high, a_high if a_high is not None else a_low
    b_low, b_high = b_low if b_low is not None else b_high, b_high if b_high is not None else b_low
    assert a_low is not None and a_high is not None and b_low is not None and b_high is not None
    return a_high < b_low or b_high < a_low
