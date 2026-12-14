"""Common interface for job sources.

Every provider turns its own API format into ``SourceJob`` records. The
ingestion pipeline only depends on this module, so a new source is added by
writing one adapter and registering it in ``registry.py``.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

ProviderKind = Literal["ats", "aggregator"]


class SourceSalary(BaseModel):
    """Salary exactly as the provider states it (structured or as text)."""

    model_config = ConfigDict(frozen=True)

    min: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, ge=0)
    currency: str | None = None
    interval: str | None = None  # provider wording, normalised later
    is_estimated: bool = False
    text: str | None = None  # free-text salary (e.g. Jooble "17,600 UAH")


class SourceJob(BaseModel):
    """One listing in a provider-neutral shape. Values are as the source gave them."""

    model_config = ConfigDict(frozen=True)

    source: str
    source_job_id: str = Field(min_length=1, max_length=200)
    feed: str
    title: str = Field(min_length=1)
    company_name: str | None = None
    company_name_from_config: bool = False
    company_website: str | None = None
    location: str | None = None
    country: str | None = None  # ISO 3166-1 alpha-2 when the source provides it
    description_html: str | None = None
    description_text: str | None = None
    description_is_snippet: bool = False
    # Named sections the source keeps separately (Lever "lists"): (heading, html)
    sections: tuple[tuple[str, str], ...] = ()
    source_url: str | None = None
    application_url: str | None = None
    application_url_kind: Literal["employer", "aggregator"] = "employer"
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    employment_type: str | None = None  # raw provider wording
    workplace_type: str | None = None  # raw provider wording
    salary: SourceSalary | None = None


@dataclass(frozen=True)
class FeedSpec:
    """One configured unit of fetching, e.g. one Greenhouse board or one Adzuna search."""

    key: str  # stored on every listing, e.g. "greenhouse:acme"
    label: str
    # True when a successful fetch returns every open job of the feed, so jobs that are
    # missing from it have been removed by the employer.
    is_complete_snapshot: bool
    params: dict[str, str] = field(default_factory=dict)


@dataclass
class FeedResult:
    jobs: list[SourceJob]
    invalid: int = 0
    # False when pagination stopped early (page cap), so absence does not mean removal.
    complete: bool = True


class ProviderError(Exception):
    """A provider request failed. ``code`` and ``message`` are safe to store and show."""

    def __init__(self, code: str, message: str, *, retryable: bool, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.status_code = status_code


class JobProvider(Protocol):
    name: str
    label: str
    kind: ProviderKind
    requires_credentials: bool
    attribution: str | None

    def is_configured(self) -> bool: ...

    def feeds(self) -> list[FeedSpec]: ...

    def fetch_feed(self, feed: FeedSpec) -> FeedResult: ...


def parse_feed_list(value: str) -> list[tuple[str, str | None]]:
    """Parse "acme, globex=Globex Corp" into [("acme", None), ("globex", "Globex Corp")]."""
    entries: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for raw in value.split(","):
        raw = raw.strip()
        if not raw:
            continue
        token, _, display = raw.partition("=")
        token = token.strip()
        if not token or token in seen:
            continue
        seen.add(token)
        entries.append((token, display.strip() or None))
    return entries


def parse_keywords(value: str) -> list[str]:
    seen: list[str] = []
    for raw in value.split(","):
        keyword = " ".join(raw.split())
        if keyword and keyword.lower() not in {item.lower() for item in seen}:
            seen.append(keyword)
    return seen
