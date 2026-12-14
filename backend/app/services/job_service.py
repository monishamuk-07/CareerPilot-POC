"""Job search, job details, manual jobs, and source status.

Visibility rule, applied to every query: a user sees shared provider jobs
(``owner_user_id IS NULL``) and the manual jobs they added themselves. Another
user's manual job is indistinguishable from a job that does not exist.
"""

import math
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, case, exists, func, literal, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.job_discovery.normalization import normalize_source_job
from app.job_sources.base import JobProvider, SourceJob, SourceSalary
from app.models.job import MANUAL_SOURCE, Job, JobSourceListing
from app.models.job_ingestion_run import SUCCESSFUL_STATUSES, JobIngestionRun, RunStatus
from app.models.user import User
from app.schemas.job import (
    FieldSourceRead,
    FilterOption,
    IngestionStatusRead,
    JobDetail,
    JobFiltersRead,
    JobListResponse,
    JobSearchParams,
    JobSourceRead,
    JobSourcesRead,
    JobSourceStatus,
    JobSummary,
    ManualJobCreate,
    SourceRunRead,
)

SOURCE_LABELS = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "adzuna": "Adzuna",
    "jooble": "Jooble",
    MANUAL_SOURCE: "Added by you",
}
ATTRIBUTIONS = {"adzuna": "Jobs by Adzuna", "jooble": "Jobs via Jooble"}
EXCERPT_CHARS = 280
MAX_SEARCH_TERMS = 8


class JobNotFoundError(Exception):
    pass


class JobNotDeletableError(Exception):
    pass


class ManualJobLimitError(Exception):
    pass


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _excerpt(text: str) -> str:
    flat = " ".join(line.lstrip("- ") for line in text.splitlines() if line.strip())
    if len(flat) <= EXCERPT_CHARS:
        return flat
    return flat[:EXCERPT_CHARS].rsplit(" ", 1)[0] + " …"


def _search_terms(query: str) -> list[str]:
    terms = [term for term in re.findall(r"[\w+#.]+", query.lower()) if term.strip(".")]
    return list(dict.fromkeys(term.strip(".") for term in terms))[:MAX_SEARCH_TERMS]


class JobService:
    def __init__(self, db: Session, now: datetime | None = None) -> None:
        self._db = db
        self._now = now or datetime.now(UTC)

    # ------------------------------------------------------------------ visibility
    @staticmethod
    def _visible(user: User) -> ColumnElement[bool]:
        return or_(Job.owner_user_id.is_(None), Job.owner_user_id == user.id)

    def _listed(self) -> ColumnElement[bool]:
        """Active and not past its expiry date."""
        return and_(Job.is_active.is_(True), or_(Job.expires_at.is_(None), Job.expires_at > self._now))

    # Shared with job matching, so ownership and "listed" rules live in one place.
    def visible_condition(self, user: User) -> ColumnElement[bool]:
        """Shared provider jobs, plus manual jobs owned by ``user``."""
        return self._visible(user)

    def listed_condition(self) -> ColumnElement[bool]:
        """Active and not past its expiry date."""
        return self._listed()

    def listing_counts(self, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        return self._listing_counts(job_ids)

    def _get_visible(self, user: User, job_id: uuid.UUID) -> Job:
        job = self._db.scalar(select(Job).where(Job.id == job_id, self._visible(user)))
        if job is None:
            raise JobNotFoundError
        return job

    # ------------------------------------------------------------------ search
    def search(self, user: User, params: JobSearchParams) -> JobListResponse:
        conditions: list[ColumnElement[bool]] = [self._visible(user), self._listed()]
        if params.scope == "shared":
            conditions.append(Job.owner_user_id.is_(None))
        elif params.scope == "mine":
            conditions.append(Job.owner_user_id == user.id)

        title, company, description = func.lower(Job.title), func.lower(func.coalesce(Job.company_name, "")), func.lower(Job.description)
        score: ColumnElement[Any] = literal(0)
        terms = _search_terms(params.q) if params.q else []
        for term in terms:
            pattern = _like(term)
            conditions.append(
                or_(
                    title.like(pattern, escape="\\"),
                    company.like(pattern, escape="\\"),
                    description.like(pattern, escape="\\"),
                )
            )
            score = (
                score
                + case((title.like(pattern, escape="\\"), 3), else_=0)
                + case((company.like(pattern, escape="\\"), 2), else_=0)
                + case((description.like(pattern, escape="\\"), 1), else_=0)
            )
        if len(terms) > 1:
            score = score + case((title.like(_like(" ".join(terms)), escape="\\"), 5), else_=0)

        if params.location:
            conditions.append(
                func.lower(func.coalesce(Job.location, "")).like(_like(params.location.lower()), escape="\\")
            )
        if params.country:
            conditions.append(Job.country == params.country.upper())
        if params.employment_type:
            conditions.append(Job.employment_type.in_(params.employment_type))
        if params.workplace_type:
            conditions.append(Job.workplace_type.in_(params.workplace_type))
        if params.experience_min is not None or params.experience_max is not None:
            low = params.experience_min if params.experience_min is not None else 0
            high = params.experience_max if params.experience_max is not None else 100
            # The job's stated range must overlap the requested range; unstated experience is excluded.
            conditions.extend(
                [
                    Job.experience_min.is_not(None),
                    Job.experience_min <= high,
                    or_(Job.experience_max.is_(None), Job.experience_max >= low),
                ]
            )
        if params.salary_min is not None:
            conditions.append(func.coalesce(Job.salary_max, Job.salary_min) >= params.salary_min)
        if params.salary_currency:
            conditions.append(Job.salary_currency == params.salary_currency.upper())
        if params.salary_interval:
            conditions.append(Job.salary_interval == params.salary_interval)
        if params.posted_within_days:
            since = self._now - timedelta(days=params.posted_within_days)
            conditions.append(func.coalesce(Job.posted_at, Job.created_at) >= since)
        if params.source:
            conditions.append(
                or_(
                    Job.source.in_(params.source),
                    exists().where(JobSourceListing.job_id == Job.id, JobSourceListing.source.in_(params.source)),
                )
            )

        newest = func.coalesce(Job.posted_at, Job.created_at)
        sort = params.sort if terms else "newest"
        query: Select[Any] = select(Job).where(*conditions)
        if sort == "relevance":
            query = query.order_by(score.desc(), newest.desc(), Job.id)
        else:
            query = query.order_by(newest.desc(), Job.id)

        total = self._db.scalar(select(func.count()).select_from(select(Job.id).where(*conditions).subquery())) or 0
        offset = (params.page - 1) * params.page_size
        jobs = list(self._db.scalars(query.offset(offset).limit(params.page_size)))
        counts = self._listing_counts([job.id for job in jobs])
        return JobListResponse(
            items=[self.to_summary(job, counts.get(job.id, 0)) for job in jobs],
            page=params.page,
            page_size=params.page_size,
            total=total,
            total_pages=max(1, math.ceil(total / params.page_size)),
            sort=sort,
        )

    def _listing_counts(self, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not job_ids:
            return {}
        rows = self._db.execute(
            select(JobSourceListing.job_id, func.count())
            .where(JobSourceListing.job_id.in_(job_ids))
            .group_by(JobSourceListing.job_id)
        )
        return {job_id: count for job_id, count in rows}

    # ------------------------------------------------------------------ details
    def get(self, user: User, job_id: uuid.UUID) -> JobDetail:
        return self.to_detail(self._get_visible(user, job_id))

    def filters(self, user: User) -> JobFiltersRead:
        base = (self._visible(user), self._listed())

        def options(column: Any, labels: dict[str, str] | None = None) -> list[FilterOption]:
            rows = self._db.execute(
                select(column, func.count()).where(*base, column.is_not(None)).group_by(column).order_by(
                    func.count().desc(), column
                )
            )
            return [
                FilterOption(value=value, label=(labels or {}).get(value, value), count=count)
                for value, count in rows
            ]

        total = self._db.scalar(select(func.count()).select_from(select(Job.id).where(*base).subquery())) or 0
        return JobFiltersRead(
            countries=options(Job.country),
            employment_types=options(Job.employment_type),
            workplace_types=options(Job.workplace_type),
            sources=options(Job.source, SOURCE_LABELS),
            salary_currencies=options(Job.salary_currency),
            total_active=total,
        )

    # ------------------------------------------------------------------ manual jobs
    def create_manual(self, user: User, data: ManualJobCreate, settings: Settings) -> JobDetail:
        owned = self._db.scalar(select(func.count()).select_from(Job).where(Job.owner_user_id == user.id)) or 0
        if owned >= settings.job_manual_max_per_user:
            raise ManualJobLimitError

        salary = None
        if data.salary_min is not None or data.salary_max is not None:
            salary = SourceSalary(
                min=data.salary_min,
                max=data.salary_max,
                currency=data.salary_currency.upper() if data.salary_currency else None,
                interval=data.salary_interval.value if data.salary_interval else None,
            )
        source_job = SourceJob(
            source=MANUAL_SOURCE,
            source_job_id=str(uuid.uuid4()),
            feed=MANUAL_SOURCE,
            title=data.title,
            company_name=data.company_name,
            location=data.location,
            country=data.country.upper() if data.country else None,
            description_text=data.description,
            application_url=data.application_url,
            source_url=None,
            salary=salary,
        )
        item = normalize_source_job(source_job, field_origin="user")
        fields = dict(item.field_sources)
        if data.employment_type is not None:
            item.employment_type = data.employment_type.value
            fields["employment_type"] = {"origin": "user", "source": MANUAL_SOURCE}
        if data.workplace_type is not None:
            item.workplace_type = data.workplace_type.value
            fields["workplace_type"] = {"origin": "user", "source": MANUAL_SOURCE}
        item.field_sources = fields

        job = Job(**item.column_values(), owner_user_id=user.id, is_active=True)
        self._db.add(job)
        self._db.commit()
        self._db.refresh(job)
        return self.to_detail(job)

    def delete_manual(self, user: User, job_id: uuid.UUID) -> None:
        job = self._get_visible(user, job_id)
        if job.owner_user_id != user.id:
            raise JobNotDeletableError
        self._db.delete(job)
        self._db.commit()

    # ------------------------------------------------------------------ serialisation
    def to_summary(self, job: Job, source_count: int) -> JobSummary:
        return JobSummary(
            id=job.id,
            title=job.title,
            company_name=job.company_name,
            location=job.location,
            country=job.country,
            employment_type=job.employment_type,  # type: ignore[arg-type]
            workplace_type=job.workplace_type,  # type: ignore[arg-type]
            experience_min=job.experience_min,
            experience_max=job.experience_max,
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            salary_currency=job.salary_currency,
            salary_interval=job.salary_interval,
            salary_is_estimated=job.salary_is_estimated,
            posted_at=job.posted_at,
            first_seen_at=job.created_at,
            expires_at=job.expires_at,
            # Never present an expired listing as active, even before the next sweep.
            is_active=job.is_active and not (job.expires_at is not None and job.expires_at <= self._now),
            source=job.source,
            source_label=SOURCE_LABELS.get(job.source, job.source.title()),
            attribution=ATTRIBUTIONS.get(job.source),
            application_url=job.application_url,
            application_url_kind=job.application_url_kind,  # type: ignore[arg-type]
            description_excerpt=_excerpt(job.description),
            description_is_snippet=job.description_is_snippet,
            skills=list(job.skills or [])[:12],
            is_manual=job.is_manual,
            source_count=source_count,
        )

    def to_detail(self, job: Job) -> JobDetail:
        listings = list(
            self._db.scalars(
                select(JobSourceListing)
                .where(JobSourceListing.job_id == job.id)
                .order_by(JobSourceListing.first_seen_at, JobSourceListing.source)
            )
        )
        summary = self.to_summary(job, len(listings))
        field_sources: dict[str, FieldSourceRead] = {}
        for name, value in (job.field_sources or {}).items():
            try:
                field_sources[name] = FieldSourceRead.model_validate(value)
            except ValueError:
                continue
        return JobDetail(
            **summary.model_dump(),
            description=job.description,
            responsibilities=list(job.responsibilities or []),
            required_skills=list(job.required_skills or []),
            preferred_skills=list(job.preferred_skills or []),
            company_website=job.company_website,
            source_url=job.source_url,
            last_seen_at=job.last_seen_at,
            deactivated_at=job.deactivated_at,
            field_sources=field_sources,
            sources=[
                JobSourceRead(
                    source=listing.source,
                    source_label=SOURCE_LABELS.get(listing.source, listing.source.title()),
                    source_job_id=listing.source_job_id,
                    source_url=listing.source_url,
                    application_url=listing.application_url,
                    match_method=listing.match_method,  # type: ignore[arg-type]
                    is_active=listing.is_active,
                    first_seen_at=listing.first_seen_at,
                    last_seen_at=listing.last_seen_at,
                    removed_at=listing.removed_at,
                    attribution=ATTRIBUTIONS.get(listing.source),
                )
                for listing in listings
            ],
        )


# ---------------------------------------------------------------------- sources and runs
def _run_read(run: JobIngestionRun) -> SourceRunRead:
    return SourceRunRead(
        id=run.id,
        source=run.source,
        trigger=run.trigger,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        stats=run.stats(),
        error_code=run.error_code,
        error_message=run.error_message,
        feed_errors=list(run.feed_errors or []),
    )


class JobSourceStatusService:
    def __init__(self, db: Session, settings: Settings, providers: dict[str, JobProvider]) -> None:
        self._db = db
        self._settings = settings
        self._providers = providers

    def sources(self, user: User) -> JobSourcesRead:
        statuses: list[JobSourceStatus] = []
        for provider in self._providers.values():
            configured = provider.is_configured()
            last_run = self._db.scalar(
                select(JobIngestionRun)
                .where(JobIngestionRun.source == provider.name)
                .order_by(JobIngestionRun.started_at.desc())
                .limit(1)
            )
            last_success = self._db.scalar(
                select(func.max(JobIngestionRun.finished_at)).where(
                    JobIngestionRun.source == provider.name, JobIngestionRun.status.in_(SUCCESSFUL_STATUSES)
                )
            )
            active = self._db.scalar(
                select(func.count()).select_from(JobSourceListing).where(
                    JobSourceListing.source == provider.name, JobSourceListing.is_active.is_(True)
                )
            ) or 0
            statuses.append(
                JobSourceStatus(
                    name=provider.name,
                    label=provider.label,
                    kind=provider.kind,
                    requires_credentials=provider.requires_credentials,
                    configured=configured,
                    feeds=[feed.label for feed in provider.feeds()] if configured else [],
                    attribution=provider.attribution,
                    active_jobs=active,
                    last_run=_run_read(last_run) if last_run else None,
                    last_success_at=last_success,
                    running=last_run is not None and last_run.status == RunStatus.RUNNING.value,
                )
            )
        return JobSourcesRead(
            sources=statuses,
            schedule_minutes=self._settings.job_ingest_interval_minutes,
            ingestion_mode=self._settings.job_ingestion_mode,
            can_trigger=user.is_admin,
        )

    def status(self, limit: int = 25) -> IngestionStatusRead:
        runs = list(
            self._db.scalars(select(JobIngestionRun).order_by(JobIngestionRun.started_at.desc()).limit(limit))
        )
        running = list(
            self._db.scalars(
                select(JobIngestionRun.source).where(JobIngestionRun.status == RunStatus.RUNNING.value)
            )
        )
        return IngestionStatusRead(runs=[_run_read(run) for run in runs], running=sorted(set(running)))
