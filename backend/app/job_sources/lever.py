"""Lever Postings API (public, no credentials).

Docs: https://github.com/lever/postings-api
* ``GET https://api.lever.co/v0/postings/{site}?mode=json&skip=N&limit=M``
  (EU accounts: ``https://api.eu.lever.co``) -> a JSON array of published postings.
* Fields used: ``id``, ``text``, ``categories``, ``country``, ``workplaceType``,
  ``description``, ``lists``, ``additional``, ``hostedUrl``, ``applyUrl``,
  ``salaryRange``, and ``createdAt`` when present (not documented, so optional).
The API does not return the company name: it comes from configuration
(``LEVER_SITES=site=Company``) or falls back to the site name.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.job_sources.base import FeedResult, FeedSpec, SourceJob, SourceSalary
from app.job_sources.common import check_token, clean_str, invalid_response, parse_datetime, validate_items
from app.job_sources.http import ProviderHttpClient

API_BASES = {"global": "https://api.lever.co/v0/postings", "eu": "https://api.eu.lever.co/v0/postings"}
PAGE_SIZE = 100


class _Categories(BaseModel):
    model_config = ConfigDict(extra="ignore")
    location: str | None = None
    commitment: str | None = None
    team: str | None = None
    department: str | None = None
    allLocations: list[str] | None = None  # noqa: N815 - provider field name


class _ListSection(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: str = ""
    content: str = ""


class _SalaryRange(BaseModel):
    model_config = ConfigDict(extra="ignore")
    currency: str | None = None
    interval: str | None = None
    min: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, ge=0)


class LeverPosting(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=500)
    categories: _Categories | None = None
    country: str | None = None
    workplaceType: str | None = None  # noqa: N815
    description: str | None = None
    lists: list[_ListSection] = Field(default_factory=list)
    additional: str | None = None
    hostedUrl: str | None = None  # noqa: N815
    applyUrl: str | None = None  # noqa: N815
    createdAt: int | None = None  # noqa: N815
    salaryRange: _SalaryRange | None = None  # noqa: N815


class LeverProvider:
    name = "lever"
    label = "Lever job sites"
    kind = "ats"
    requires_credentials = False
    attribution = None

    def __init__(
        self, sites: list[tuple[str, str | None]], region: str, http: ProviderHttpClient, max_jobs: int
    ) -> None:
        self._sites = sites
        self._base = API_BASES[region]
        self._http = http
        self._max_jobs = max_jobs

    def is_configured(self) -> bool:
        return bool(self._sites)

    def feeds(self) -> list[FeedSpec]:
        return [
            FeedSpec(
                key=f"lever:{site}",
                label=display or site,
                is_complete_snapshot=True,
                params={"site": site, "company": display or ""},
            )
            for site, display in self._sites
        ]

    def fetch_feed(self, feed: FeedSpec) -> FeedResult:
        site = check_token(feed.params["site"], "Lever site name")
        company = feed.params.get("company") or site
        raw: list[Any] = []
        complete = True
        skip = 0
        while True:
            payload = self._http.request_json(
                "GET", f"{self._base}/{site}", params={"mode": "json", "skip": skip, "limit": PAGE_SIZE}
            )
            if not isinstance(payload, list):
                raise invalid_response()
            raw.extend(payload)
            if len(payload) < PAGE_SIZE:
                break
            if len(raw) >= self._max_jobs:
                complete = False
                break
            skip += PAGE_SIZE

        postings, invalid = validate_items(raw, LeverPosting, self._max_jobs)
        jobs = [self._to_source_job(posting, feed, company) for posting in postings]
        return FeedResult(jobs=jobs, invalid=invalid, complete=complete and len(raw) <= self._max_jobs)

    def _to_source_job(self, posting: LeverPosting, feed: FeedSpec, company: str) -> SourceJob:
        categories = posting.categories or _Categories()
        salary = None
        if posting.salaryRange and (posting.salaryRange.min is not None or posting.salaryRange.max is not None):
            salary = SourceSalary(
                min=posting.salaryRange.min,
                max=posting.salaryRange.max,
                currency=posting.salaryRange.currency,
                interval=posting.salaryRange.interval,
            )
        description = "".join(part for part in (posting.description, posting.additional) if part)
        sections = tuple((item.text, item.content) for item in posting.lists if item.text or item.content)
        return SourceJob(
            source=self.name,
            source_job_id=posting.id,
            feed=feed.key,
            title=posting.text,
            company_name=company,
            company_name_from_config=True,
            location=clean_str(categories.location, 300),
            country=posting.country,
            description_html=description,
            sections=sections,
            source_url=posting.hostedUrl,
            application_url=posting.applyUrl or posting.hostedUrl,
            application_url_kind="employer",
            posted_at=parse_datetime(posting.createdAt),
            employment_type=categories.commitment,
            workplace_type=posting.workplaceType,
            salary=salary,
        )
