"""Job ingestion pipeline: fetch -> validate -> normalise -> deduplicate -> upsert -> deactivate.

Reliability rules:

* One running ingestion per provider (database-enforced). A run that crashed is
  marked ``failed``/``abandoned`` once the time limit has passed.
* Feeds are stored one at a time and committed separately, so a later failure
  does not lose earlier work.
* A failed feed changes nothing in the database: existing jobs stay as they are.
* Jobs are only deactivated, never deleted:
  - ATS feeds (Greenhouse, Lever) return every open posting, so after a complete,
    successful fetch, listings missing from it are marked removed. An empty
    response from a feed that had several active jobs is treated as suspicious
    and ignored.
  - Search feeds (Adzuna, Jooble) are never complete, so their listings are
    marked inactive only when a successful fetch has not returned them for
    ``JOB_STALE_AFTER_DAYS``.
  - Jobs whose ``expires_at`` has passed are marked inactive.
"""

import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.job_discovery.dedup import companies_compatible, conflicting_attributes, descriptions_match
from app.job_discovery.normalization import NormalizedJob, normalize_source_job
from app.job_sources.base import FeedResult, FeedSpec, JobProvider, ProviderError
from app.models.job import Job, JobSourceListing, MatchMethod
from app.models.job_ingestion_run import JobIngestionRun, RunStatus, RunTrigger

logger = logging.getLogger(__name__)

# An ATS feed that suddenly returns nothing while this many jobs are active is not trusted.
EMPTY_FEED_GUARD = 3
_FILLABLE_SCALARS = ("company_website", "country", "posted_at")


@dataclass
class FeedStats:
    fetched: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    linked_duplicates: int = 0
    invalid: int = 0
    deactivated: int = 0

    def add_to(self, run: JobIngestionRun) -> None:
        for name, value in self.__dict__.items():
            setattr(run, name, getattr(run, name) + value)


@dataclass
class RunOutcome:
    source: str
    status: str  # a RunStatus value, or "already_running" / "not_configured"
    run_id: uuid.UUID | None = None
    # True when the run failed only for reasons that may go away (timeouts, 5xx, 429).
    retryable: bool = False
    stats: dict[str, int] = field(default_factory=dict)


class JobIngestionService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        providers: dict[str, JobProvider],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._providers = providers
        self._now = now

    # ------------------------------------------------------------------ public API
    def run(
        self,
        source_names: Iterable[str] | None = None,
        trigger: RunTrigger = RunTrigger.SCHEDULED,
        requested_by: uuid.UUID | None = None,
    ) -> list[RunOutcome]:
        names = list(source_names) if source_names else list(self._providers)
        outcomes: list[RunOutcome] = []
        for name in names:
            provider = self._providers.get(name)
            if provider is None or not provider.is_configured():
                outcomes.append(RunOutcome(name, "not_configured"))
                continue
            outcomes.append(self.run_provider(provider, trigger, requested_by))
        return outcomes

    def run_provider(
        self, provider: JobProvider, trigger: RunTrigger, requested_by: uuid.UUID | None = None
    ) -> RunOutcome:
        with self._session_factory() as session:
            run = self._start_run(session, provider.name, trigger, requested_by)
            if run is None:
                logger.info("Job ingestion skipped, already running: source=%s", provider.name)
                return RunOutcome(provider.name, "already_running")
            logger.info("Job ingestion started: source=%s run_id=%s", provider.name, run.id)

            feeds = provider.feeds()
            run.feeds_total = len(feeds)
            session.commit()
            errors: list[dict[str, Any]] = []
            succeeded_feeds: list[FeedSpec] = []

            for feed in feeds:
                try:
                    result = provider.fetch_feed(feed)
                except ProviderError as exc:
                    errors.append({"feed": feed.key, "code": exc.code, "retryable": exc.retryable})
                    logger.warning("Job feed failed: source=%s feed=%s code=%s", provider.name, feed.key, exc.code)
                    continue
                except Exception as exc:  # noqa: BLE001 - one broken adapter must not stop the others
                    errors.append({"feed": feed.key, "code": "internal_error", "retryable": False})
                    logger.error("Job feed crashed: source=%s feed=%s error=%s",
                                 provider.name, feed.key, type(exc).__name__)
                    continue
                try:
                    stats, warning = self._store_feed(session, provider, feed, result)
                    stats.add_to(run)
                    run.feeds_succeeded += 1
                    if warning:
                        errors.append({"feed": feed.key, "code": warning, "retryable": False, "warning": True})
                    session.commit()
                    succeeded_feeds.append(feed)
                except SQLAlchemyError as exc:
                    session.rollback()
                    run = session.get(JobIngestionRun, run.id) or run
                    errors.append({"feed": feed.key, "code": "database_error", "retryable": True})
                    logger.error("Job feed could not be stored: source=%s feed=%s error=%s",
                                 provider.name, feed.key, type(exc).__name__)

            try:
                run.deactivated += self._sweep(session, provider, succeeded_feeds)
                session.commit()
            except SQLAlchemyError:
                session.rollback()
                run = session.get(JobIngestionRun, run.id) or run
                errors.append({"feed": "*", "code": "database_error", "retryable": True})

            return self._finish(session, run, errors)

    # ------------------------------------------------------------------ run bookkeeping
    def _start_run(
        self, session: Session, source: str, trigger: RunTrigger, requested_by: uuid.UUID | None
    ) -> JobIngestionRun | None:
        now = self._now()
        cutoff = now - timedelta(seconds=self._settings.job_ingest_time_limit_seconds + 60)
        session.execute(
            update(JobIngestionRun)
            .where(
                JobIngestionRun.source == source,
                JobIngestionRun.status == RunStatus.RUNNING.value,
                JobIngestionRun.started_at < cutoff,
            )
            .values(
                status=RunStatus.FAILED.value,
                finished_at=now,
                error_code="abandoned",
                error_message="The run stopped unexpectedly and was abandoned.",
            )
        )
        session.commit()
        run = JobIngestionRun(
            source=source,
            trigger=trigger.value,
            requested_by_user_id=requested_by,
            status=RunStatus.RUNNING.value,
            started_at=now,
            feed_errors=[],
        )
        session.add(run)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return None
        return run

    def _finish(self, session: Session, run: JobIngestionRun, errors: list[dict[str, Any]]) -> RunOutcome:
        failures = [error for error in errors if not error.get("warning")]
        if run.feeds_total == 0:
            status, code, message = RunStatus.FAILED, "no_feeds", "No feeds are configured for this source."
        elif not failures:
            status, code, message = RunStatus.SUCCEEDED, None, None
        elif run.feeds_succeeded > 0:
            status, code = RunStatus.PARTIAL, failures[0]["code"]
            message = f"{len(failures)} of {run.feeds_total} feeds failed. Existing jobs from them were kept."
        else:
            status, code = RunStatus.FAILED, failures[0]["code"]
            message = "No feed could be fetched. Existing jobs were kept unchanged."
        run.status = status.value
        run.error_code = code
        run.error_message = message
        run.feed_errors = errors
        run.finished_at = self._now()
        session.commit()
        retryable = status == RunStatus.FAILED and bool(failures) and all(error["retryable"] for error in failures)
        logger.info(
            "Job ingestion finished: source=%s run_id=%s status=%s stats=%s",
            run.source, run.id, run.status, run.stats(),
        )
        return RunOutcome(run.source, run.status, run.id, retryable, run.stats())

    # ------------------------------------------------------------------ storing
    def _store_feed(
        self, session: Session, provider: JobProvider, feed: FeedSpec, result: FeedResult
    ) -> tuple[FeedStats, str | None]:
        now = self._now()
        stats = FeedStats(fetched=len(result.jobs), invalid=result.invalid)
        seen: set[str] = set()
        for source_job in result.jobs:
            if source_job.source_job_id in seen:
                continue
            seen.add(source_job.source_job_id)
            try:
                normalized = normalize_source_job(source_job)
            except Exception as exc:  # noqa: BLE001 - a malformed listing is counted, not fatal
                stats.invalid += 1
                logger.warning("Job listing could not be normalised: source=%s error=%s",
                               provider.name, type(exc).__name__)
                continue
            outcome = self._upsert(session, normalized, provider.kind, now)
            setattr(stats, outcome, getattr(stats, outcome) + 1)
            session.flush()

        warning = None
        if feed.is_complete_snapshot and result.complete:
            active = list(
                session.scalars(
                    select(JobSourceListing).where(
                        JobSourceListing.source_feed == feed.key, JobSourceListing.is_active.is_(True)
                    )
                )
            )
            missing = [listing for listing in active if listing.source_job_id not in seen]
            if not seen and len(missing) >= EMPTY_FEED_GUARD:
                warning = "empty_feed_ignored"
                logger.warning("Empty ATS feed ignored: source=%s feed=%s active=%s",
                               provider.name, feed.key, len(missing))
            else:
                stats.deactivated += self._deactivate_listings(session, missing, now)
        return stats, warning

    def _upsert(self, session: Session, item: NormalizedJob, kind: str, now: datetime) -> str:
        listing = session.scalar(
            select(JobSourceListing).where(
                JobSourceListing.source == item.source, JobSourceListing.source_job_id == item.source_job_id
            )
        )
        payload_hash = item.payload_hash
        if listing is not None:
            job = listing.job
            was_active = listing.is_active and job.is_active
            listing.last_seen_at = now
            listing.is_active = True
            listing.removed_at = None
            listing.source_feed = item.feed
            if listing.payload_hash == payload_hash and was_active:
                job.last_seen_at = now
                return "unchanged"
            listing.payload_hash = payload_hash
            listing.source_url = item.source_url
            listing.application_url = item.application_url
            if job.source == item.source and job.source_job_id == item.source_job_id:
                self._apply(job, item)
            else:
                self._fill_missing(job, item)
            self._activate(job, now)
            return "updated"

        match = self._find_duplicate(session, item, kind)
        if match is not None:
            job, method = match
            session.add(self._new_listing(job, item, payload_hash, method, now))
            if job.description_is_snippet and not item.description_is_snippet:
                # The employer's full posting is better than an aggregator snippet.
                self._apply(job, item)
            else:
                self._fill_missing(job, item)
            self._activate(job, now)
            return "linked_duplicates"

        job = Job(**item.column_values(), owner_user_id=None, last_seen_at=now)
        job.is_active = not self._expired(job, now)
        session.add(job)
        session.flush()
        session.add(self._new_listing(job, item, payload_hash, MatchMethod.NEW, now))
        return "created"

    @staticmethod
    def _new_listing(
        job: Job, item: NormalizedJob, payload_hash: str, method: MatchMethod, now: datetime
    ) -> JobSourceListing:
        return JobSourceListing(
            job_id=job.id,
            source=item.source,
            source_job_id=item.source_job_id,
            source_feed=item.feed,
            source_url=item.source_url,
            application_url=item.application_url,
            payload_hash=payload_hash,
            match_method=method.value,
            is_active=True,
            first_seen_at=now,
            last_seen_at=now,
        )

    @staticmethod
    def _expired(job: Job, now: datetime) -> bool:
        return job.expires_at is not None and job.expires_at <= now

    def _activate(self, job: Job, now: datetime) -> None:
        job.last_seen_at = now
        if self._expired(job, now):
            job.is_active = False
            return
        job.is_active = True
        job.deactivated_at = None

    @staticmethod
    def _apply(job: Job, item: NormalizedJob) -> None:
        for name, value in item.column_values().items():
            setattr(job, name, value)

    @staticmethod
    def _fill_missing(job: Job, item: NormalizedJob) -> None:
        """A secondary source only fills gaps; it never overwrites the primary source's data."""
        sources = dict(job.field_sources or {})

        def note(field_name: str) -> None:
            if field_name in item.field_sources:
                sources[field_name] = item.field_sources[field_name]

        for name in _FILLABLE_SCALARS:
            if getattr(job, name) is None and getattr(item, name) is not None:
                setattr(job, name, getattr(item, name))
                note(name)
        if job.location is None and item.location:
            job.location, job.location_normalized = item.location, item.location_normalized
            note("location")
        if job.employment_type == "unknown" and item.employment_type != "unknown":
            job.employment_type = item.employment_type
            note("employment_type")
        if job.workplace_type == "unknown" and item.workplace_type != "unknown":
            job.workplace_type = item.workplace_type
            note("workplace_type")
        if job.experience_min is None and job.experience_max is None and item.experience_min is not None:
            job.experience_min, job.experience_max = item.experience_min, item.experience_max
            note("experience")
        if job.salary_min is None and job.salary_max is None and (item.salary_min or item.salary_max):
            job.salary_min, job.salary_max = item.salary_min, item.salary_max
            job.salary_currency, job.salary_interval = item.salary_currency, item.salary_interval
            job.salary_is_estimated = item.salary_is_estimated
            note("salary")
        if not job.skills and item.skills:
            job.skills = item.skills
            job.required_skills = item.required_skills
            job.preferred_skills = item.preferred_skills
            note("skills")
        if not job.responsibilities and item.responsibilities:
            job.responsibilities = item.responsibilities
            note("responsibilities")
        job.field_sources = sources

    # ------------------------------------------------------------------ duplicates
    def _find_duplicate(
        self, session: Session, item: NormalizedJob, kind: str
    ) -> tuple[Job, MatchMethod] | None:
        shared_active = (Job.owner_user_id.is_(None), Job.is_active.is_(True))
        if item.canonical_url_hash:
            for candidate in session.scalars(
                select(Job).where(Job.canonical_url_hash == item.canonical_url_hash, *shared_active).limit(5)
            ):
                if companies_compatible(candidate.company_normalized, item.company_normalized) and not (
                    kind == "ats" and self._has_feed(session, candidate, item.feed)
                ):
                    return candidate, MatchMethod.URL
        if item.dedup_key:
            for candidate in session.scalars(
                select(Job).where(Job.dedup_key == item.dedup_key, *shared_active).limit(20)
            ):
                if kind == "ats" and self._has_feed(session, candidate, item.feed):
                    continue
                if conflicting_attributes(candidate, item):
                    continue
                if descriptions_match(candidate.description, item.description):
                    return candidate, MatchMethod.CONTENT
        return None

    @staticmethod
    def _has_feed(session: Session, job: Job, feed: str) -> bool:
        return bool(
            session.scalar(
                select(
                    exists().where(JobSourceListing.job_id == job.id, JobSourceListing.source_feed == feed)
                )
            )
        )

    # ------------------------------------------------------------------ deactivation
    def _deactivate_listings(self, session: Session, listings: list[JobSourceListing], now: datetime) -> int:
        if not listings:
            return 0
        jobs: dict[uuid.UUID, Job] = {}
        for listing in listings:
            listing.is_active = False
            listing.removed_at = now
            jobs[listing.job_id] = listing.job
        session.flush()
        deactivated = 0
        for job in jobs.values():
            still_listed = session.scalar(
                select(
                    exists().where(JobSourceListing.job_id == job.id, JobSourceListing.is_active.is_(True))
                )
            )
            if not still_listed and job.is_active:
                job.is_active = False
                job.deactivated_at = now
                deactivated += 1
        return deactivated

    def _sweep(self, session: Session, provider: JobProvider, succeeded_feeds: list[FeedSpec]) -> int:
        now = self._now()
        deactivated = 0
        if provider.kind == "aggregator" and succeeded_feeds:
            cutoff = now - timedelta(days=self._settings.job_stale_after_days)
            stale = list(
                session.scalars(
                    select(JobSourceListing).where(
                        JobSourceListing.source_feed.in_([feed.key for feed in succeeded_feeds]),
                        JobSourceListing.is_active.is_(True),
                        JobSourceListing.last_seen_at < cutoff,
                    )
                )
            )
            deactivated += self._deactivate_listings(session, stale, now)
        expired = list(
            session.scalars(
                select(Job).where(
                    Job.owner_user_id.is_(None),
                    Job.is_active.is_(True),
                    Job.expires_at.is_not(None),
                    Job.expires_at <= now,
                )
            )
        )
        for job in expired:
            job.is_active = False
            job.deactivated_at = now
        return deactivated + len(expired)


def run_job_ingestion(
    source_names: list[str] | None,
    trigger: RunTrigger,
    requested_by: uuid.UUID | None = None,
) -> list[RunOutcome]:
    """Entry point for the worker and the CLI, using the process-wide settings and database."""
    from app.core.config import get_settings
    from app.core.database import get_session_factory
    from app.job_sources.registry import build_providers

    settings = get_settings()
    service = JobIngestionService(get_session_factory(), settings, build_providers(settings))
    return service.run(source_names, trigger, requested_by)
