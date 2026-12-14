"""Provider adapters and the shared HTTP client, against mocked HTTP responses (no network)."""

import json
import logging
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.job_sources.adzuna import AdzunaProvider
from app.job_sources.base import FeedSpec, ProviderError, parse_feed_list, parse_keywords
from app.job_sources.greenhouse import GreenhouseProvider
from app.job_sources.jooble import JoobleProvider
from app.job_sources.lever import PAGE_SIZE, LeverProvider
from app.job_sources.registry import build_providers
from app.tests.job_factories import (
    MockHttp,
    adzuna_result,
    greenhouse_job,
    greenhouse_jobs_payload,
    jooble_job,
    lever_posting,
)

ADZUNA_KEY = "adzuna-secret-key-123"
JOOBLE_KEY = "jooble-secret-key-1234"


def _adzuna(http: MockHttp, **overrides: object) -> AdzunaProvider:
    values: dict[str, object] = {
        "app_id": "app-id-1",
        "app_key": SecretStr(ADZUNA_KEY),
        "country": "gb",
        "keywords": "python developer",
        "location": "London",
        "max_days_old": 14,
        "max_pages": 2,
        "results_per_page": 2,
        "http": http.client("adzuna"),
        "max_jobs": 500,
    }
    values.update(overrides)
    return AdzunaProvider(**values)  # type: ignore[arg-type]


def _jooble(http: MockHttp, **overrides: object) -> JoobleProvider:
    values: dict[str, object] = {
        "api_key": SecretStr(JOOBLE_KEY),
        "host": "ua.jooble.org",
        "country": "ua",
        "keywords": "sales manager",
        "location": "Kyiv",
        "max_pages": 2,
        "results_per_page": 2,
        "http": http.client("jooble"),
        "max_jobs": 500,
    }
    values.update(overrides)
    return JoobleProvider(**values)  # type: ignore[arg-type]


# ---------------------------------------------------------------------- configuration helpers
def test_feed_and_keyword_lists_are_parsed_and_deduplicated() -> None:
    assert parse_feed_list(" acme, globex=Globex Corp ,acme,, ") == [("acme", None), ("globex", "Globex Corp")]
    assert parse_keywords("Python Developer, python developer,  data   engineer") == [
        "Python Developer",
        "data engineer",
    ]


def test_registry_reports_unconfigured_providers_without_credentials() -> None:
    settings = Settings(database_url="sqlite://", jwt_secret_key="x" * 40, _env_file=None)  # type: ignore[call-arg]
    providers = build_providers(settings)
    assert list(providers) == ["greenhouse", "lever", "adzuna", "jooble"]
    assert not any(provider.is_configured() for provider in providers.values())

    configured = Settings(
        database_url="sqlite://",
        jwt_secret_key="x" * 40,
        greenhouse_boards="acme",
        adzuna_app_id="id",
        adzuna_app_key="key",  # type: ignore[arg-type]
        adzuna_keywords="python",
        _env_file=None,  # type: ignore[call-arg]
    )
    providers = build_providers(configured)
    assert providers["greenhouse"].is_configured() and providers["adzuna"].is_configured()
    assert not providers["jooble"].is_configured()


def test_settings_reject_an_unexpected_jooble_host() -> None:
    with pytest.raises(ValueError):
        Settings(database_url="sqlite://", jwt_secret_key="x" * 40, jooble_host="evil.example.com",
                 _env_file=None)  # type: ignore[call-arg]


# ---------------------------------------------------------------------- Greenhouse
def test_greenhouse_fetches_board_name_and_unescapes_content() -> None:
    http = MockHttp().add_json({"name": "Example Data Co", "content": "<p>Hi</p>"}).add_json(
        greenhouse_jobs_payload(greenhouse_job(1), greenhouse_job(2, title="Analytics Engineer"))
    )
    provider = GreenhouseProvider([("example", None)], http.client(), max_jobs=500)
    feed = provider.feeds()[0]

    result = provider.fetch_feed(feed)

    assert feed.key == "greenhouse:example" and feed.is_complete_snapshot
    assert [str(request.url) for request in http.requests] == [
        "https://boards-api.greenhouse.io/v1/boards/example",
        "https://boards-api.greenhouse.io/v1/boards/example/jobs?content=true",
    ]
    assert result.complete and result.invalid == 0
    job = result.jobs[0]
    assert job.company_name == "Example Data Co"
    assert job.source == "greenhouse" and job.source_job_id == "1"
    assert job.location == "Remote - US"
    assert job.application_url == "https://boards.greenhouse.io/example/jobs/1"
    assert job.posted_at == datetime(2026, 11, 20, 15, 0, tzinfo=UTC)
    assert job.description_html and "&lt;h3&gt;" in job.description_html


def test_greenhouse_uses_configured_company_name_without_extra_request() -> None:
    http = MockHttp().add_json(greenhouse_jobs_payload(greenhouse_job(1)))
    provider = GreenhouseProvider([("example", "Example Inc")], http.client(), max_jobs=500)

    result = provider.fetch_feed(provider.feeds()[0])

    assert len(http.requests) == 1
    assert result.jobs[0].company_name == "Example Inc" and result.jobs[0].company_name_from_config


def test_greenhouse_counts_invalid_items_and_caps_results() -> None:
    payload = greenhouse_jobs_payload(greenhouse_job(1), {"id": 2}, {"title": "no id"}, greenhouse_job(4))
    http = MockHttp().add_json(payload)
    provider = GreenhouseProvider([("example", "Ex")], http.client(), max_jobs=3)

    result = provider.fetch_feed(provider.feeds()[0])

    assert [job.source_job_id for job in result.jobs] == ["1"]
    assert result.invalid == 2
    assert result.complete is False  # more jobs than the cap: absence does not mean removal


def test_greenhouse_rejects_a_malformed_response() -> None:
    http = MockHttp().add_json({"unexpected": []})
    provider = GreenhouseProvider([("example", "Ex")], http.client(), max_jobs=10)
    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])
    assert error.value.code == "invalid_response" and not error.value.retryable


def test_greenhouse_rejects_unsafe_board_tokens() -> None:
    http = MockHttp()
    provider = GreenhouseProvider([("../admin", None)], http.client(), max_jobs=10)
    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])
    assert error.value.code == "invalid_config"
    assert http.requests == []


def test_greenhouse_missing_board_is_not_retried() -> None:
    http = MockHttp().add_json({"status": 404, "error": "Job not found"}, status=404)
    provider = GreenhouseProvider([("missing", None)], http.client(), max_jobs=10)
    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])
    assert error.value.code == "not_found" and len(http.requests) == 1


# ---------------------------------------------------------------------- Lever
def test_lever_paginates_with_skip_and_limit() -> None:
    first = [lever_posting(f"id-{index}") for index in range(PAGE_SIZE)]
    second = [lever_posting("id-last")]
    http = MockHttp().add_json(first).add_json(second)
    provider = LeverProvider([("example", "Example Learning")], "global", http.client(), max_jobs=1000)

    result = provider.fetch_feed(provider.feeds()[0])

    assert len(result.jobs) == PAGE_SIZE + 1 and result.complete
    params = [dict(request.url.params) for request in http.requests]
    assert params == [
        {"mode": "json", "skip": "0", "limit": str(PAGE_SIZE)},
        {"mode": "json", "skip": str(PAGE_SIZE), "limit": str(PAGE_SIZE)},
    ]
    assert http.requests[0].url.host == "api.lever.co"


def test_lever_maps_fields_sections_and_salary() -> None:
    http = MockHttp().add_json([lever_posting()])
    provider = LeverProvider([("example", None)], "eu", http.client(), max_jobs=100)

    job = provider.fetch_feed(provider.feeds()[0]).jobs[0]

    assert http.requests[0].url.host == "api.eu.lever.co"
    assert job.company_name == "example" and job.company_name_from_config
    assert job.title == "Product Designer" and job.location == "London" and job.country == "GB"
    assert job.workplace_type == "hybrid" and job.employment_type == "Full-time"
    assert job.sections[0][0] == "What you'll do"
    assert job.salary and job.salary.min == 55000 and job.salary.currency == "GBP"
    assert job.salary.interval == "per-year-salary"
    assert job.application_url and job.application_url.endswith("/apply")
    assert job.posted_at is not None and job.posted_at.year == 2025


def test_lever_page_cap_marks_the_feed_incomplete() -> None:
    http = MockHttp().add_json([lever_posting(f"id-{index}") for index in range(PAGE_SIZE)])
    provider = LeverProvider([("example", None)], "global", http.client(), max_jobs=PAGE_SIZE)
    result = provider.fetch_feed(provider.feeds()[0])
    assert result.complete is False and len(http.requests) == 1


def test_lever_rejects_non_list_response() -> None:
    http = MockHttp().add_json({"ok": False, "error": "Document not found"})
    provider = LeverProvider([("example", None)], "global", http.client(), max_jobs=10)
    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])
    assert error.value.code == "invalid_response"


# ---------------------------------------------------------------------- Adzuna
def test_adzuna_sends_documented_parameters_and_maps_results() -> None:
    http = MockHttp().add_json({"results": [adzuna_result("1"), adzuna_result("2")], "count": 3}).add_json(
        {"results": [adzuna_result("3", salary_min=None, salary_max=None)], "count": 3}
    )
    provider = _adzuna(http)
    feed = provider.feeds()[0]

    result = provider.fetch_feed(feed)

    assert feed.key == "adzuna:gb:python developer" and not feed.is_complete_snapshot
    first = http.requests[0].url
    assert first.path == "/v1/api/jobs/gb/search/1"
    assert http.requests[1].url.path == "/v1/api/jobs/gb/search/2"
    assert dict(first.params) == {
        "app_id": "app-id-1",
        "app_key": ADZUNA_KEY,
        "results_per_page": "2",
        "what": "python developer",
        "where": "London",
        "max_days_old": "14",
        "sort_by": "date",
        "content-type": "application/json",
    }
    assert result.complete is False and len(result.jobs) == 3
    job = result.jobs[0]
    assert job.description_is_snippet and job.application_url_kind == "aggregator"
    assert job.country == "GB" and job.company_name == "Example Ltd"
    assert job.salary and job.salary.currency == "GBP" and job.salary.is_estimated
    assert job.salary.interval is None  # Adzuna does not state the pay period
    assert job.employment_type == "full_time"
    assert result.jobs[2].salary is None


def test_adzuna_is_not_configured_without_keywords_or_credentials() -> None:
    assert not _adzuna(MockHttp(), keywords="").is_configured()
    assert not _adzuna(MockHttp(), app_key=None).is_configured()


def test_adzuna_errors_never_contain_the_api_key(caplog: pytest.LogCaptureFixture) -> None:
    http = MockHttp().add_json({"error": "bad key"}, status=401)
    provider = _adzuna(http)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])

    assert error.value.code == "auth_failed" and not error.value.retryable
    assert ADZUNA_KEY not in str(error.value) and ADZUNA_KEY not in caplog.text
    assert len(http.requests) == 1  # authentication failures are not retried


def test_adzuna_network_errors_do_not_leak_the_url(caplog: pytest.LogCaptureFixture) -> None:
    error_with_url = httpx.ConnectError(f"failed to connect to https://api.adzuna.com/?app_key={ADZUNA_KEY}")
    http = MockHttp().add(error_with_url).add(error_with_url).add(error_with_url)
    provider = _adzuna(http)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])

    assert error.value.code == "network_error" and error.value.retryable
    assert ADZUNA_KEY not in caplog.text and ADZUNA_KEY not in error.value.message
    assert len(http.requests) == 3


# ---------------------------------------------------------------------- Jooble
def test_jooble_posts_json_and_maps_results() -> None:
    http = MockHttp().add_json({"totalCount": 3, "jobs": [jooble_job(1), jooble_job(2)]}).add_json(
        {"totalCount": 3, "jobs": [jooble_job(3, salary=None)]}
    )
    provider = _jooble(http)

    result = provider.fetch_feed(provider.feeds()[0])

    request = http.requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://ua.jooble.org/api/{JOOBLE_KEY}"
    assert json.loads(request.body) == {
        "keywords": "sales manager", "location": "Kyiv", "page": 1, "ResultOnPage": 2
    }
    assert json.loads(http.requests[1].body)["page"] == 2
    job = result.jobs[0]
    assert job.description_is_snippet and job.country == "UA" and job.employment_type == "Full-time"
    assert job.salary and job.salary.text == "17,600 UAH"
    assert job.posted_at is None  # "updated" is not a posting date
    assert result.jobs[2].salary is None


def test_jooble_stops_when_total_count_is_reached() -> None:
    http = MockHttp().add_json({"totalCount": 2, "jobs": [jooble_job(1), jooble_job(2)]})
    result = _jooble(http).fetch_feed(_jooble(http).feeds()[0])
    assert len(result.jobs) == 2 and len(http.requests) == 1


def test_jooble_rate_limit_is_retried_and_reported(caplog: pytest.LogCaptureFixture) -> None:
    http = MockHttp()
    for _ in range(3):
        http.add_json({"error": "limit"}, status=429, headers={"Retry-After": "7"})
    provider = _jooble(http)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])

    assert error.value.code == "rate_limited" and error.value.retryable
    assert http.sleeps == [7.0, 7.0]  # Retry-After honoured between the three attempts
    assert JOOBLE_KEY not in caplog.text


def test_jooble_rejects_a_key_that_could_change_the_url() -> None:
    http = MockHttp()
    provider = _jooble(http, api_key=SecretStr("abc/../../x?y"))
    with pytest.raises(ProviderError) as error:
        provider.fetch_feed(provider.feeds()[0])
    assert error.value.code == "invalid_config" and http.requests == []


# ---------------------------------------------------------------------- shared HTTP client
def test_timeouts_are_retried_with_backoff_then_succeed() -> None:
    http = MockHttp().add(httpx.ReadTimeout("slow")).add(httpx.ReadTimeout("slow")).add_json({"ok": True})
    client = http.client(max_attempts=3)
    assert client.request_json("GET", "https://example.com/feed") == {"ok": True}
    assert http.sleeps == [2.0, 4.0]


def test_timeouts_give_up_after_the_configured_attempts() -> None:
    http = MockHttp().add(httpx.ReadTimeout("slow")).add(httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as error:
        http.client(max_attempts=2).request_json("GET", "https://example.com/feed")
    assert error.value.code == "timeout" and error.value.retryable


def test_server_errors_are_retried() -> None:
    http = MockHttp().add_json({}, status=503).add_json({"jobs": []})
    assert http.client().request_json("GET", "https://example.com/feed") == {"jobs": []}
    assert len(http.requests) == 2


def test_redirects_are_not_followed() -> None:
    http = MockHttp().add(httpx.Response(302, headers={"location": "http://169.254.169.254/"}))
    with pytest.raises(ProviderError) as error:
        http.client().request_json("GET", "https://example.com/feed")
    assert error.value.code == "unexpected_redirect" and len(http.requests) == 1


def test_non_json_and_oversized_responses_are_rejected() -> None:
    http = MockHttp().add(httpx.Response(200, content=b"<html>maintenance</html>"))
    with pytest.raises(ProviderError) as error:
        http.client().request_json("GET", "https://example.com/feed")
    assert error.value.code == "invalid_response"

    big = MockHttp().add(httpx.Response(200, content=b"[" + b"1," * 5000 + b"1]"))
    with pytest.raises(ProviderError) as error:
        big.client(max_bytes=1024).request_json("GET", "https://example.com/feed")
    assert error.value.code == "response_too_large"


def test_requests_to_one_provider_are_spaced_out() -> None:
    clock = iter([0.0, 0.2, 1.0])  # request 1 at t=0; request 2 asked for at t=0.2
    http = MockHttp().add_json([]).add_json([])
    client = http.client(min_interval=1.0, monotonic=lambda: next(clock))
    client.request_json("GET", "https://example.com/a")
    client.request_json("GET", "https://example.com/b")
    assert http.sleeps == [pytest.approx(0.8)]


def test_feed_specs_do_not_expose_credentials() -> None:
    feeds: list[FeedSpec] = _adzuna(MockHttp()).feeds() + _jooble(MockHttp()).feeds()
    for feed in feeds:
        assert ADZUNA_KEY not in repr(feed) and JOOBLE_KEY not in repr(feed)
