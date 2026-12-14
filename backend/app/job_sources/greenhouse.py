"""Greenhouse Job Board API (public, no credentials).

Docs: https://developers.greenhouse.io/job-board.html
* ``GET https://boards-api.greenhouse.io/v1/boards/{board_token}`` -> ``{"name", "content"}``
* ``GET .../boards/{board_token}/jobs?content=true`` -> ``{"jobs": [...], "meta": {"total"}}``
  (all published posts at once; ``content`` is entity-escaped HTML).
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.job_sources.base import FeedResult, FeedSpec, SourceJob
from app.job_sources.common import (
    check_token,
    clean_str,
    invalid_response,
    parse_datetime,
    validate_items,
)
from app.job_sources.http import ProviderHttpClient

API_BASE = "https://boards-api.greenhouse.io/v1/boards"


class _Location(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None


class GreenhouseJob(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int | str
    title: str = Field(min_length=1, max_length=500)
    absolute_url: str | None = None
    location: _Location | None = None
    content: str | None = None
    updated_at: str | None = None
    first_published: str | None = None
    company_name: str | None = None


class _JobsPage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    jobs: list[Any]


class _Board(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None


class GreenhouseProvider:
    name = "greenhouse"
    label = "Greenhouse job boards"
    kind = "ats"
    requires_credentials = False
    attribution = None

    def __init__(self, boards: list[tuple[str, str | None]], http: ProviderHttpClient, max_jobs: int) -> None:
        self._boards = boards
        self._http = http
        self._max_jobs = max_jobs

    def is_configured(self) -> bool:
        return bool(self._boards)

    def feeds(self) -> list[FeedSpec]:
        return [
            FeedSpec(
                key=f"greenhouse:{token}",
                label=display or token,
                is_complete_snapshot=True,
                params={"token": token, "company": display or ""},
            )
            for token, display in self._boards
        ]

    def _board_name(self, token: str) -> str | None:
        try:
            board = _Board.model_validate(self._http.request_json("GET", f"{API_BASE}/{token}"))
        except ValueError:
            return None
        return clean_str(board.name, 200)

    def fetch_feed(self, feed: FeedSpec) -> FeedResult:
        token = check_token(feed.params["token"], "Greenhouse board token")
        company = feed.params.get("company") or None
        from_config = company is not None
        if company is None:
            company = self._board_name(token)

        payload = self._http.request_json("GET", f"{API_BASE}/{token}/jobs", params={"content": "true"})
        try:
            page = _JobsPage.model_validate(payload)
        except ValueError:
            raise invalid_response() from None
        items, invalid = validate_items(page.jobs, GreenhouseJob, self._max_jobs)

        jobs = [
            SourceJob(
                source=self.name,
                source_job_id=str(item.id),
                feed=feed.key,
                title=item.title,
                company_name=company or clean_str(item.company_name, 200),
                company_name_from_config=from_config,
                location=clean_str(item.location.name if item.location else None, 300),
                description_html=item.content,
                source_url=item.absolute_url,
                application_url=item.absolute_url,
                application_url_kind="employer",
                # first_published is the posting date; updated_at is not, so it is not used.
                posted_at=parse_datetime(item.first_published),
            )
            for item in items
        ]
        return FeedResult(jobs=jobs, invalid=invalid, complete=len(page.jobs) <= self._max_jobs)
