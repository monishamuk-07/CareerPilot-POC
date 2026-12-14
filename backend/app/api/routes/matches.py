"""Job matches for the signed-in user.

There is no route that takes a user id: every query is scoped to the current
user, and another user's match or run returns 404 exactly like a missing one.
Scores are relevance estimates, not hiring probabilities.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.core.rate_limit import rate_limiter
from app.models.job_match import MatchRunTrigger
from app.schemas.match import MatchDetail, MatchListParams, MatchListResponse, MatchRunRead, MatchSummaryRead, RefreshAccepted
from app.services.match_dispatch import MatchQueueUnavailableError, dispatch_refresh
from app.services.match_query_service import MatchNotFoundError, MatchQueryService, RunNotFoundError, run_read
from app.services.match_runtime import MatchRuntime, get_match_runtime
from app.services.matching_service import ProfileNotReadyError, request_refresh

router = APIRouter(prefix="/matches", tags=["matches"], dependencies=[Depends(no_store)])

MatchRuntimeDep = Annotated[MatchRuntime, Depends(get_match_runtime)]


def _limit(bucket: str, limit: int, window_seconds: float):  # type: ignore[no-untyped-def]
    def dependency(current_user: CurrentUser) -> None:
        rate_limiter.check(bucket, str(current_user.id), limit, window_seconds)

    return Depends(dependency)


@router.get(
    "",
    response_model=MatchListResponse,
    summary="Your ranked job matches",
    dependencies=[_limit("matches:read", 120, 60)],
    responses={422: {"description": "Invalid query parameters"}, 429: {"description": "Too many requests"}},
)
def list_matches(
    params: Annotated[MatchListParams, Query()], current_user: CurrentUser, db: DbSession, runtime: MatchRuntimeDep
) -> MatchListResponse:
    return MatchQueryService(db, runtime).list(current_user, params)


@router.get(
    "/summary",
    response_model=MatchSummaryRead,
    summary="Match overview: counts, staleness, refresh status, top skills",
    dependencies=[_limit("matches:read", 120, 60)],
)
def match_summary(current_user: CurrentUser, db: DbSession, runtime: MatchRuntimeDep) -> MatchSummaryRead:
    return MatchQueryService(db, runtime).summary(current_user)


@router.post(
    "/refresh",
    response_model=RefreshAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Recalculate your matches in the background",
    dependencies=[Depends(require_csrf), _limit("matches:refresh", 10, 3600)],
    responses={
        403: {"description": "Bad CSRF token"},
        409: {"description": "Your profile has nothing to match yet"},
        429: {"description": "Too many refresh requests"},
        503: {"description": "Background queue unavailable"},
    },
)
def refresh_matches(
    current_user: CurrentUser, db: DbSession, runtime: MatchRuntimeDep, background_tasks: BackgroundTasks
) -> RefreshAccepted:
    try:
        run, created = request_refresh(db, runtime, current_user, MatchRunTrigger.MANUAL)
    except ProfileNotReadyError:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Upload a resume or add skills and experience to your profile before matching.",
        ) from None
    if created:
        try:
            dispatch_refresh(runtime, run.id, background_tasks)
        except MatchQueueUnavailableError:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, detail="The background worker queue is unavailable"
            ) from None
    return RefreshAccepted(run=run_read(run), created=created, mode=runtime.settings.match_processing_mode)


@router.get(
    "/runs/{run_id}",
    response_model=MatchRunRead,
    summary="Status of one of your match refreshes",
    dependencies=[_limit("matches:read", 120, 60)],
    responses={404: {"description": "Run not found"}},
)
def get_run(run_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: MatchRuntimeDep) -> MatchRunRead:
    try:
        return MatchQueryService(db, runtime).get_run(current_user, run_id)
    except RunNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Refresh not found") from None


@router.get(
    "/{match_id}",
    response_model=MatchDetail,
    summary="One match with its full explanation",
    dependencies=[_limit("matches:read", 120, 60)],
    responses={404: {"description": "Match not found"}},
)
def get_match(match_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: MatchRuntimeDep) -> MatchDetail:
    try:
        return MatchQueryService(db, runtime).get(current_user, match_id)
    except MatchNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Match not found") from None
