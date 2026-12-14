"""Job discovery endpoints.

* Everyone signed in can search shared provider jobs and their own manual jobs.
* Manual jobs are private to the user who added them.
* Triggering ingestion is limited to operators (``users.is_admin``).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.core.rate_limit import rate_limiter
from app.models.user import User
from app.schemas.job import (
    IngestAccepted,
    IngestionStatusRead,
    IngestRequest,
    JobDetail,
    JobFiltersRead,
    JobListResponse,
    JobSearchParams,
    JobSourcesRead,
    ManualJobCreate,
)
from app.services.job_dispatch import IngestionQueueUnavailableError, dispatch_ingestion
from app.services.job_runtime import JobRuntime, get_job_runtime
from app.services.job_service import (
    JobNotDeletableError,
    JobNotFoundError,
    JobService,
    JobSourceStatusService,
    ManualJobLimitError,
)

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(no_store)])

JobRuntimeDep = Annotated[JobRuntime, Depends(get_job_runtime)]
_NOT_FOUND = {404: {"description": "Job not found"}}


def _limit(bucket: str, limit: int, window_seconds: float):  # type: ignore[no-untyped-def]
    def dependency(current_user: CurrentUser) -> None:
        rate_limiter.check(bucket, str(current_user.id), limit, window_seconds)

    return Depends(dependency)


def require_admin(current_user: CurrentUser) -> User:
    if not current_user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only operators can start job ingestion")
    return current_user


@router.get(
    "",
    response_model=JobListResponse,
    summary="Search active jobs",
    dependencies=[_limit("jobs:search", 120, 60)],
    responses={422: {"description": "Invalid query parameters"}, 429: {"description": "Too many requests"}},
)
def search_jobs(
    params: Annotated[JobSearchParams, Query()], current_user: CurrentUser, db: DbSession
) -> JobListResponse:
    return JobService(db).search(current_user, params)


@router.get("/filters", response_model=JobFiltersRead, summary="Available filter values with counts")
def job_filters(current_user: CurrentUser, db: DbSession) -> JobFiltersRead:
    return JobService(db).filters(current_user)


@router.get("/sources", response_model=JobSourcesRead, summary="Job sources, configuration, and last sync")
def job_sources(current_user: CurrentUser, db: DbSession, runtime: JobRuntimeDep) -> JobSourcesRead:
    return JobSourceStatusService(db, runtime.settings, runtime.providers()).sources(current_user)


@router.get("/ingestion-status", response_model=IngestionStatusRead, summary="Recent ingestion runs")
def ingestion_status(current_user: CurrentUser, db: DbSession, runtime: JobRuntimeDep) -> IngestionStatusRead:
    return JobSourceStatusService(db, runtime.settings, runtime.providers()).status()


@router.post(
    "/ingest",
    response_model=IngestAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start ingestion for some or all configured sources (operators only)",
    dependencies=[Depends(require_csrf), _limit("jobs:ingest", 10, 3600)],
    responses={
        400: {"description": "Unknown or unconfigured source"},
        403: {"description": "Not an operator, or bad CSRF token"},
        503: {"description": "Background queue unavailable"},
    },
)
def start_ingestion(
    body: IngestRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: DbSession,
    runtime: JobRuntimeDep,
    background_tasks: BackgroundTasks,
) -> IngestAccepted:
    providers = runtime.providers()
    requested = list(dict.fromkeys(body.sources)) or [name for name, p in providers.items() if p.is_configured()]
    unknown = [name for name in requested if name not in providers]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Unknown job source")
    skipped: dict[str, str] = {}
    queued: list[str] = []
    running = set(JobSourceStatusService(db, runtime.settings, providers).status(limit=0).running)
    for name in requested:
        if not providers[name].is_configured():
            skipped[name] = "not_configured"
        elif name in running:
            skipped[name] = "already_running"
        else:
            queued.append(name)
    if body.sources and not queued:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="None of the requested sources can be ingested now")
    if queued:
        try:
            dispatch_ingestion(runtime, queued, admin.id, background_tasks)
        except IngestionQueueUnavailableError:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, detail="The background worker queue is unavailable"
            ) from None
    return IngestAccepted(queued=queued, skipped=skipped, mode=runtime.settings.job_ingestion_mode)


@router.post(
    "/manual",
    response_model=JobDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Add a job description manually (visible only to you)",
    dependencies=[Depends(require_csrf), _limit("jobs:manual", 30, 3600)],
    responses={409: {"description": "Manual job limit reached"}, 422: {"description": "Invalid input"}},
)
def create_manual_job(
    body: ManualJobCreate, current_user: CurrentUser, db: DbSession, runtime: JobRuntimeDep
) -> JobDetail:
    try:
        return JobService(db).create_manual(current_user, body, runtime.settings)
    except ManualJobLimitError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="You have reached the maximum number of saved jobs. Delete one first."
        ) from None


@router.get("/{job_id}", response_model=JobDetail, summary="Job details", responses=_NOT_FOUND)
def get_job(job_id: uuid.UUID, current_user: CurrentUser, db: DbSession) -> JobDetail:
    try:
        return JobService(db).get(current_user, job_id)
    except JobNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Job not found") from None


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a job you added manually",
    dependencies=[Depends(require_csrf)],
    responses={**_NOT_FOUND, 403: {"description": "Only jobs you added can be deleted"}},
)
def delete_job(job_id: uuid.UUID, current_user: CurrentUser, db: DbSession) -> None:
    try:
        JobService(db).delete_manual(current_user, job_id)
    except JobNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Job not found") from None
    except JobNotDeletableError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only jobs you added can be deleted") from None
