"""Adzuna search API (needs ADZUNA_APP_ID and ADZUNA_APP_KEY).

Docs: https://developer.adzuna.com/docs/search
* ``GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`` with ``app_id``,
  ``app_key``, ``results_per_page``, ``what``, ``where``, ``max_days_old``, ``sort_by``.
* Response: ``{"results": [...], "count": N}``. Descriptions are snippets only.
* Terms: listings shown to users must be attributed to Adzuna with a link.
  Commercial use needs a licence from Adzuna.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.job_sources.base import FeedResult, FeedSpec, SourceJob, SourceSalary, parse_keywords
from app.job_sources.common import clean_str, invalid_response, parse_datetime, validate_items
from app.job_sources.http import ProviderHttpClient

API_BASE = "https://api.adzuna.com/v1/api/jobs"
# Adzuna salaries are given in the local currency of the country searched.
COUNTRY_CURRENCY = {
    "gb": "GBP", "us": "USD", "ca": "CAD", "au": "AUD", "nz": "NZD", "in": "INR", "sg": "SGD",
    "za": "ZAR", "de": "EUR", "fr": "EUR", "nl": "EUR", "it": "EUR", "es": "EUR", "at": "EUR",
    "be": "EUR", "pl": "PLN", "br": "BRL", "mx": "MXN", "ch": "CHF",
}


class _Named(BaseModel):
    model_config = ConfigDict(extra="ignore")
    display_name: str | None = None


class _Location(_Named):
    area: list[str] | None = None


class AdzunaJob(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str | int
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    redirect_url: str | None = None
    created: str | None = None
    company: _Named | None = None
    location: _Location | None = None
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_is_predicted: str | int | bool | None = None
    contract_type: str | None = None
    contract_time: str | None = None


class _Page(BaseModel):
    model_config = ConfigDict(extra="ignore")
    results: list[Any]
    count: int | None = None


class AdzunaProvider:
    name = "adzuna"
    label = "Adzuna"
    kind = "aggregator"
    requires_credentials = True
    attribution = "Jobs by Adzuna"

    def __init__(
        self,
        *,
        app_id: str | None,
        app_key: SecretStr | None,
        country: str,
        keywords: str,
        location: str,
        max_days_old: int,
        max_pages: int,
        results_per_page: int,
        http: ProviderHttpClient,
        max_jobs: int,
    ) -> None:
        self._app_id = app_id
        self._app_key = app_key
        self._country = country
        self._keywords = parse_keywords(keywords)
        self._location = " ".join(location.split())
        self._max_days_old = max_days_old
        self._max_pages = max_pages
        self._per_page = results_per_page
        self._http = http
        self._max_jobs = max_jobs

    def is_configured(self) -> bool:
        return bool(self._app_id and self._app_key and self._app_key.get_secret_value() and self._keywords)

    def feeds(self) -> list[FeedSpec]:
        suffix = f" in {self._location}" if self._location else ""
        return [
            FeedSpec(
                key=f"adzuna:{self._country}:{keyword.lower()}"[:300],
                label=f"“{keyword}”{suffix} ({self._country.upper()})",
                is_complete_snapshot=False,
                params={"what": keyword},
            )
            for keyword in self._keywords
        ]

    def fetch_feed(self, feed: FeedSpec) -> FeedResult:
        assert self._app_id and self._app_key  # guarded by is_configured()
        raw: list[Any] = []
        for page_number in range(1, self._max_pages + 1):
            params: dict[str, Any] = {
                "app_id": self._app_id,
                "app_key": self._app_key.get_secret_value(),
                "results_per_page": self._per_page,
                "what": feed.params["what"],
                "max_days_old": self._max_days_old,
                "sort_by": "date",
                "content-type": "application/json",
            }
            if self._location:
                params["where"] = self._location
            payload = self._http.request_json(
                "GET", f"{API_BASE}/{self._country}/search/{page_number}", params=params
            )
            try:
                page = _Page.model_validate(payload)
            except ValueError:
                raise invalid_response() from None
            raw.extend(page.results)
            if len(page.results) < self._per_page or len(raw) >= self._max_jobs:
                break

        items, invalid = validate_items(raw, AdzunaJob, self._max_jobs)
        jobs = [self._to_source_job(item, feed) for item in items]
        # A search result is never a complete list of an employer's jobs.
        return FeedResult(jobs=jobs, invalid=invalid, complete=False)

    def _to_source_job(self, item: AdzunaJob, feed: FeedSpec) -> SourceJob:
        salary = None
        if item.salary_min is not None or item.salary_max is not None:
            low, high = item.salary_min, item.salary_max
            if low is not None and high is not None and low > high:
                low, high = high, low
            salary = SourceSalary(
                min=low,
                max=high,
                currency=COUNTRY_CURRENCY.get(self._country),
                # Adzuna does not state the pay period in the API response.
                interval=None,
                is_estimated=str(item.salary_is_predicted).strip().lower() in {"1", "true"},
            )
        employment = item.contract_time or (item.contract_type if item.contract_type == "contract" else None)
        return SourceJob(
            source=self.name,
            source_job_id=str(item.id),
            feed=feed.key,
            title=item.title,
            company_name=clean_str(item.company.display_name if item.company else None, 200),
            location=clean_str(item.location.display_name if item.location else None, 300),
            country=self._country.upper(),
            description_html=item.description,
            description_is_snippet=True,
            source_url=item.redirect_url,
            application_url=item.redirect_url,
            application_url_kind="aggregator",
            posted_at=parse_datetime(item.created),
            employment_type=employment,
            salary=salary,
        )
