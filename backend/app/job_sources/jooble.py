"""Jooble REST API (needs JOOBLE_API_KEY).

Docs: https://jooble.org/api/about and the Jooble help-centre "REST API documentation".
* ``POST https://jooble.org/api/{api_key}`` with JSON ``{"keywords", "location", "page",
  "ResultOnPage"}``. Each country domain (uk.jooble.org, de.jooble.org ...) needs its own key.
* Response: ``{"totalCount": N, "jobs": [{"id", "title", "location", "snippet", "salary",
  "source", "type", "link", "company", "updated"}]}``. Descriptions are snippets only.
* Free keys allow about 100 requests per day, so the defaults fetch one page per keyword.
"""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.job_sources.base import FeedResult, FeedSpec, ProviderError, SourceJob, SourceSalary, parse_keywords
from app.job_sources.common import clean_str, invalid_response, validate_items
from app.job_sources.http import ProviderHttpClient

_KEY = re.compile(r"^[A-Za-z0-9-]{8,128}$")


class JoobleJob(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int | str
    title: str = Field(min_length=1, max_length=500)
    location: str | None = None
    snippet: str | None = None
    salary: str | None = None
    source: str | None = None
    type: str | None = None
    link: str | None = None
    company: str | None = None
    updated: str | None = None


class _Page(BaseModel):
    model_config = ConfigDict(extra="ignore")
    jobs: list[Any]
    totalCount: int | None = None  # noqa: N815


class JoobleProvider:
    name = "jooble"
    label = "Jooble"
    kind = "aggregator"
    requires_credentials = True
    attribution = "Jobs via Jooble"

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        host: str,
        country: str | None,
        keywords: str,
        location: str,
        max_pages: int,
        results_per_page: int,
        http: ProviderHttpClient,
        max_jobs: int,
    ) -> None:
        self._api_key = api_key
        self._host = host
        self._country = country.upper() if country else None
        self._keywords = parse_keywords(keywords)
        self._location = " ".join(location.split())
        self._max_pages = max_pages
        self._per_page = results_per_page
        self._http = http
        self._max_jobs = max_jobs

    def is_configured(self) -> bool:
        return bool(self._api_key and self._api_key.get_secret_value() and self._keywords)

    def feeds(self) -> list[FeedSpec]:
        suffix = f" in {self._location}" if self._location else ""
        return [
            FeedSpec(
                key=f"jooble:{self._host}:{keyword.lower()}"[:300],
                label=f"“{keyword}”{suffix} ({self._host})",
                is_complete_snapshot=False,
                params={"keywords": keyword},
            )
            for keyword in self._keywords
        ]

    def fetch_feed(self, feed: FeedSpec) -> FeedResult:
        assert self._api_key is not None
        key = self._api_key.get_secret_value()
        if not _KEY.match(key):
            raise ProviderError("invalid_config", "The configured Jooble API key is not valid", retryable=False)
        raw: list[Any] = []
        for page_number in range(1, self._max_pages + 1):
            payload = self._http.request_json(
                "POST",
                f"https://{self._host}/api/{key}",
                json_body={
                    "keywords": feed.params["keywords"],
                    "location": self._location,
                    "page": page_number,
                    "ResultOnPage": self._per_page,
                },
                headers={"Content-Type": "application/json"},
            )
            try:
                page = _Page.model_validate(payload)
            except ValueError:
                raise invalid_response() from None
            raw.extend(page.jobs)
            total = page.totalCount if page.totalCount is not None else 0
            if len(page.jobs) < self._per_page or len(raw) >= min(total, self._max_jobs):
                break

        items, invalid = validate_items(raw, JoobleJob, self._max_jobs)
        return FeedResult(jobs=[self._to_source_job(item, feed) for item in items], invalid=invalid, complete=False)

    def _to_source_job(self, item: JoobleJob, feed: FeedSpec) -> SourceJob:
        salary_text = clean_str(item.salary, 120)
        return SourceJob(
            source=self.name,
            source_job_id=str(item.id),
            feed=feed.key,
            title=item.title,
            company_name=clean_str(item.company, 200),
            location=clean_str(item.location, 300),
            country=self._country,
            description_html=item.snippet,
            description_is_snippet=True,
            source_url=item.link,
            application_url=item.link,
            application_url_kind="aggregator",
            # "updated" is the last change on Jooble, not the posting date, so it is not used.
            posted_at=None,
            employment_type=clean_str(item.type, 50),
            salary=SourceSalary(text=salary_text) if salary_text else None,
        )
