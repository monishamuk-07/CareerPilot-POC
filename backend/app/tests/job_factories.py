"""Test data for job discovery: a scripted provider and payloads shaped like each provider's API.

The payload shapes follow the providers' public documentation. Company names
and texts are invented for tests only.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from app.job_sources.base import FeedResult, FeedSpec, ProviderError, SourceJob, SourceSalary
from app.job_sources.http import ProviderHttpClient

BACKEND_DESCRIPTION = (
    "<h2>About the role</h2><p>Example Analytics is hiring a backend engineer to build the data platform "
    "that powers reporting for thousands of small businesses across Europe.</p>"
    "<h3>What you'll do</h3><ul><li>Design and build REST APIs in Python and FastAPI</li>"
    "<li>Own PostgreSQL schemas and query performance</li><li>Deploy services on AWS with Docker</li></ul>"
    "<h3>Requirements</h3><ul><li>4+ years of professional experience building backend services</li>"
    "<li>Strong Python and SQL skills</li><li>Experience with Kubernetes is a plus</li></ul>"
    "<p>Salary: €65,000 - €80,000 per year</p>"
)


def source_job(**overrides: Any) -> SourceJob:
    """A full, employer-hosted listing (like Greenhouse). Override any field."""
    values: dict[str, Any] = {
        "source": "greenhouse",
        "source_job_id": "1001",
        "feed": "greenhouse:example",
        "title": "Senior Backend Engineer",
        "company_name": "Example Analytics",
        "location": "Berlin, Germany",
        "description_html": BACKEND_DESCRIPTION,
        "source_url": "https://boards.greenhouse.io/example/jobs/1001",
        "application_url": "https://boards.greenhouse.io/example/jobs/1001",
        "application_url_kind": "employer",
        "posted_at": datetime(2026, 11, 20, 9, 0, tzinfo=UTC),
    }
    values.update(overrides)
    return SourceJob(**values)


def snippet_of(description_html: str, words: int = 60) -> str:
    """The first words of a description, cut like an aggregator snippet."""
    from app.job_discovery.html_text import html_to_blocks, render_blocks

    text = render_blocks(html_to_blocks(description_html)).replace("\n", " ")
    return " ".join(text.split()[:words]) + "..."


def aggregator_job(**overrides: Any) -> SourceJob:
    values: dict[str, Any] = {
        "source": "adzuna",
        "source_job_id": "4401",
        "feed": "adzuna:de:backend engineer",
        "title": "Senior Backend Engineer",
        "company_name": "Example Analytics GmbH",
        "location": "Berlin",
        "country": "DE",
        "description_html": snippet_of(BACKEND_DESCRIPTION),
        "description_is_snippet": True,
        "source_url": "https://www.adzuna.de/land/ad/4401?se=abc",
        "application_url": "https://www.adzuna.de/land/ad/4401?se=abc",
        "application_url_kind": "aggregator",
        "salary": SourceSalary(min=65000, max=80000, currency="EUR", is_estimated=False),
    }
    values.update(overrides)
    return SourceJob(**values)


@dataclass
class FakeJobProvider:
    """A provider whose feeds return scripted results or errors, in order."""

    name: str = "greenhouse"
    label: str = "Greenhouse job boards"
    kind: str = "ats"
    requires_credentials: bool = False
    attribution: str | None = None
    feed_specs: list[FeedSpec] = field(default_factory=lambda: [FeedSpec("greenhouse:example", "Example", True)])
    # feed key -> list of results/errors returned by successive fetches
    script: dict[str, list[FeedResult | Exception]] = field(default_factory=dict)
    configured: bool = True
    calls: list[str] = field(default_factory=list)

    def is_configured(self) -> bool:
        return self.configured

    def feeds(self) -> list[FeedSpec]:
        return self.feed_specs

    def queue(self, feed: str, *results: FeedResult | Exception) -> "FakeJobProvider":
        self.script.setdefault(feed, []).extend(results)
        return self

    def fetch_feed(self, feed: FeedSpec) -> FeedResult:
        self.calls.append(feed.key)
        queue = self.script.get(feed.key, [])
        if not queue:
            raise AssertionError(f"no scripted result for {feed.key}")
        result = queue.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def timeout_error() -> ProviderError:
    return ProviderError("timeout", "The provider did not respond in time", retryable=True)


# ---------------------------------------------------------------------- HTTP mocking
@dataclass
class RecordedRequest:
    method: str
    url: httpx.URL
    body: bytes
    headers: httpx.Headers


@dataclass
class MockHttp:
    """httpx transport returning queued responses and recording requests."""

    responses: list[httpx.Response | Exception | Callable[[httpx.Request], httpx.Response]] = field(
        default_factory=list
    )
    requests: list[RecordedRequest] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)

    def add_json(self, payload: Any, status: int = 200, headers: dict[str, str] | None = None) -> "MockHttp":
        self.responses.append(
            httpx.Response(status, content=json.dumps(payload).encode(), headers={
                "content-type": "application/json", **(headers or {})})
        )
        return self

    def add(self, item: httpx.Response | Exception) -> "MockHttp":
        self.responses.append(item)
        return self

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(RecordedRequest(request.method, request.url, request.read(), request.headers))
        if not self.responses:
            raise AssertionError("unexpected request")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item) and not isinstance(item, httpx.Response):
            return item(request)
        return item

    def client(self, name: str = "test", *, max_attempts: int = 3, min_interval: float = 0.0,
               max_bytes: int = 5 * 1024 * 1024, monotonic: Callable[[], float] | None = None) -> ProviderHttpClient:
        kwargs: dict[str, Any] = {"monotonic": monotonic} if monotonic else {}
        return ProviderHttpClient(
            name,
            timeout_seconds=5,
            max_attempts=max_attempts,
            min_interval_seconds=min_interval,
            max_response_bytes=max_bytes,
            transport=httpx.MockTransport(self._handle),
            sleep=self.sleeps.append,
            **kwargs,
        )


def greenhouse_jobs_payload(*jobs: dict[str, Any]) -> dict[str, Any]:
    return {"jobs": list(jobs), "meta": {"total": len(jobs)}}


def greenhouse_job(job_id: int = 127817, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "id": job_id,
        "internal_job_id": 144381,
        "title": "Data Engineer",
        "updated_at": "2026-11-28T15:40:42-05:00",
        "first_published": "2026-11-20T10:00:00-05:00",
        "requisition_id": "50",
        "location": {"name": "Remote - US"},
        "absolute_url": f"https://boards.greenhouse.io/example/jobs/{job_id}",
        "language": "en",
        "metadata": None,
        # Greenhouse returns description HTML entity-escaped.
        "content": "&lt;h3&gt;Requirements&lt;/h3&gt;&lt;ul&gt;&lt;li&gt;3+ years of experience with Python and "
                   "Apache Airflow&lt;/li&gt;&lt;/ul&gt;&lt;p&gt;Pay range: $120,000 - $150,000 per year&lt;/p&gt;"
                   "&lt;script&gt;alert(1)&lt;/script&gt;",
        "departments": [{"id": 1, "name": "Data", "parent_id": None, "child_ids": []}],
        "offices": [],
    }
    job.update(overrides)
    return job


def lever_posting(posting_id: str = "5ac21346-8e0c-4494-8e7a-3eb92ff77902", **overrides: Any) -> dict[str, Any]:
    posting: dict[str, Any] = {
        "id": posting_id,
        "text": "Product Designer",
        "categories": {"location": "London", "commitment": "Full-time", "team": "Design",
                       "department": "Product", "allLocations": ["London"]},
        "country": "GB",
        "workplaceType": "hybrid",
        "description": "<div><b>About us</b></div><div>We design tools for teachers.</div>",
        "descriptionPlain": "About us\nWe design tools for teachers.",
        "lists": [
            {"text": "What you'll do", "content": "<li>Run user research</li><li>Ship designs in Figma</li>"},
            {"text": "Nice to have", "content": "<li>Experience with React</li>"},
        ],
        "additional": "<div>We offer flexible hours.</div>",
        "hostedUrl": f"https://jobs.lever.co/example/{posting_id}",
        "applyUrl": f"https://jobs.lever.co/example/{posting_id}/apply",
        "createdAt": 1764000000000,
        "salaryRange": {"currency": "GBP", "interval": "per-year-salary", "min": 55000, "max": 70000},
    }
    posting.update(overrides)
    return posting


def adzuna_result(job_id: str = "4401", **overrides: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "__CLASS__": "Adzuna::API::Response::Job",
        "id": job_id,
        "title": "<strong>Python</strong> Developer",
        "description": "We are looking for a <strong>Python</strong> developer with 2+ years of experience ...",
        "redirect_url": f"https://www.adzuna.co.uk/jobs/land/ad/{job_id}?se=xyz",
        "created": "2026-11-25T08:07:39Z",
        "company": {"__CLASS__": "Adzuna::API::Response::Company", "display_name": "Example Ltd"},
        "location": {"__CLASS__": "Adzuna::API::Response::Location", "display_name": "Marlow, Buckinghamshire",
                     "area": ["UK", "South East England", "Buckinghamshire", "Marlow"]},
        "salary_min": 45000,
        "salary_max": 55000,
        "salary_is_predicted": "1",
        "contract_type": "permanent",
        "contract_time": "full_time",
        "category": {"__CLASS__": "Adzuna::API::Response::Category", "label": "IT Jobs", "tag": "it-jobs"},
    }
    result.update(overrides)
    return result


def jooble_job(job_id: int = 1234567890, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "id": job_id,
        "title": "Sales Manager",
        "location": "Kyiv",
        "snippet": "This is a great opportunity to join our team&nbsp;...",
        "salary": "17,600 UAH",
        "source": "example-board.com",
        "type": "Full-time",
        "link": f"https://ua.jooble.org/jdp/{job_id}",
        "company": "Example Corp",
        "updated": "2026-11-15T12:55:35.3870000",
    }
    job.update(overrides)
    return job
