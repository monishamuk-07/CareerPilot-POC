"""Builds the configured job providers. Adding a source means adding it here."""

from collections.abc import Callable

import httpx

from app.core.config import Settings
from app.job_sources.adzuna import AdzunaProvider
from app.job_sources.base import JobProvider, parse_feed_list
from app.job_sources.greenhouse import GreenhouseProvider
from app.job_sources.http import ProviderHttpClient
from app.job_sources.jooble import JoobleProvider
from app.job_sources.lever import LeverProvider

PROVIDER_NAMES: tuple[str, ...] = ("greenhouse", "lever", "adzuna", "jooble")

HttpFactory = Callable[[str], ProviderHttpClient]


def default_http_factory(
    settings: Settings, *, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] | None = None
) -> HttpFactory:
    def build(provider_name: str) -> ProviderHttpClient:
        kwargs = {"sleep": sleep} if sleep is not None else {}
        return ProviderHttpClient(
            provider_name,
            timeout_seconds=settings.job_provider_timeout_seconds,
            max_attempts=settings.job_provider_max_attempts,
            min_interval_seconds=settings.job_provider_min_interval_seconds,
            max_response_bytes=settings.job_provider_max_response_bytes,
            transport=transport,
            **kwargs,
        )

    return build


def build_providers(settings: Settings, http_factory: HttpFactory | None = None) -> dict[str, JobProvider]:
    """Every known provider, configured or not, keyed by name (in display order)."""
    factory = http_factory or default_http_factory(settings)
    max_jobs = settings.job_ingest_max_jobs_per_feed
    providers: list[JobProvider] = [
        GreenhouseProvider(parse_feed_list(settings.greenhouse_boards), factory("greenhouse"), max_jobs),
        LeverProvider(parse_feed_list(settings.lever_sites), settings.lever_region, factory("lever"), max_jobs),
        AdzunaProvider(
            app_id=settings.adzuna_app_id,
            app_key=settings.adzuna_app_key,
            country=settings.adzuna_country,
            keywords=settings.adzuna_keywords,
            location=settings.adzuna_location,
            max_days_old=settings.adzuna_max_days_old,
            max_pages=settings.adzuna_max_pages,
            results_per_page=settings.adzuna_results_per_page,
            http=factory("adzuna"),
            max_jobs=max_jobs,
        ),
        JoobleProvider(
            api_key=settings.jooble_api_key,
            host=settings.jooble_host,
            country=settings.jooble_country,
            keywords=settings.jooble_keywords,
            location=settings.jooble_location,
            max_pages=settings.jooble_max_pages,
            results_per_page=settings.jooble_results_per_page,
            http=factory("jooble"),
            max_jobs=max_jobs,
        ),
    ]
    return {provider.name: provider for provider in providers}
