"""Application tracker for the signed-in user (Phase 7: application copilot).

No route takes a user id: every query is scoped to the current user, and another
user's application, resume, ATS analysis or private job returns 404 exactly like
a missing one. CareerPilot never submits applications or sends messages: it
records what the user did.
"""

import uuid
from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.ats.jd_analysis import InvalidJobDescription
from app.core.rate_limit import rate_limiter
from app.schemas.application import (
    ApplicationCreate,
    ApplicationCreated,
    ApplicationDetail,
    ApplicationList,
    ApplicationListParams,
    ApplicationUpdate,
    StatusChange,
)
from app.services.application_service import (
    ApplicationNotFoundError,
    ApplicationService,
    InvalidApplicationChange,
    LinkedRecordNotFoundError,
)
from app.services.copilot_runtime import CopilotRuntime, get_copilot_runtime

router = APIRouter(prefix="/applications", tags=["applications"], dependencies=[Depends(no_store)])

CopilotRuntimeDep = Annotated[CopilotRuntime, Depends(get_copilot_runtime)]
NOT_FOUND = {404: {"description": "Application not found"}}
T = TypeVar("T")


def limit(bucket: str, max_requests: int, window_seconds: float):  # type: ignore[no-untyped-def]
    def dependency(current_user: CurrentUser) -> None:
        rate_limiter.check(bucket, str(current_user.id), max_requests, window_seconds)

    return Depends(dependency)


def run(action: Callable[[], T]) -> T:
    """Translate service errors into HTTP responses (shared by the document routes)."""
    try:
        return action()
    except ApplicationNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Application not found") from None
    except LinkedRecordNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.what} not found") from None
    except InvalidJobDescription as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message) from None
    except InvalidApplicationChange as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message) from None


WRITE_LIMIT = limit("applications:write", 60, 60)
READ_LIMIT = limit("applications:read", 120, 60)


@router.post(
    "",
    response_model=ApplicationCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Track an application for a saved job or a pasted job description",
    dependencies=[Depends(require_csrf), WRITE_LIMIT],
    responses={
        200: {"description": "This job is already tracked: the existing application is returned"},
        403: {"description": "Bad CSRF token"},
        404: {"description": "Job, resume or ATS analysis not found"},
        422: {"description": "Invalid request or job description"},
        429: {"description": "Too many requests"},
    },
)
def create_application(
    payload: ApplicationCreate, response: Response, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep,
) -> ApplicationCreated:
    service = ApplicationService(db, runtime)
    application, created = run(lambda: service.create(current_user, payload))
    if not created:
        response.status_code = status.HTTP_200_OK
    return ApplicationCreated(application=service.detail_of(current_user, application), created=created)


@router.get(
    "",
    response_model=ApplicationList,
    summary="Your applications with counts per status",
    dependencies=[READ_LIMIT],
    responses={422: {"description": "Invalid query parameters"}},
)
def list_applications(
    params: Annotated[ApplicationListParams, Query()], current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep,
) -> ApplicationList:
    return ApplicationService(db, runtime).list_applications(current_user, params)


@router.get(
    "/{application_id}",
    response_model=ApplicationDetail,
    summary="One application with its status history and related ATS analyses",
    dependencies=[READ_LIMIT],
    responses=NOT_FOUND,
)
def get_application(
    application_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: CopilotRuntimeDep
) -> ApplicationDetail:
    service = ApplicationService(db, runtime)
    return run(lambda: service.detail(current_user, application_id))


@router.patch(
    "/{application_id}",
    response_model=ApplicationDetail,
    summary="Update notes, dates, links, or the details of a pasted job description",
    dependencies=[Depends(require_csrf), WRITE_LIMIT],
    responses={404: {"description": "Application, resume or ATS analysis not found"},
               422: {"description": "Invalid change"}},
)
def update_application(
    application_id: uuid.UUID, payload: ApplicationUpdate, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep,
) -> ApplicationDetail:
    service = ApplicationService(db, runtime)
    application = run(lambda: service.update(current_user, application_id, payload))
    return service.detail_of(current_user, application)


@router.post(
    "/{application_id}/status",
    response_model=ApplicationDetail,
    summary="Record a status change (kept in the application's history)",
    dependencies=[Depends(require_csrf), WRITE_LIMIT],
    responses={**NOT_FOUND, 422: {"description": "Same status, or an invalid date"}},
)
def change_status(
    application_id: uuid.UUID, payload: StatusChange, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep,
) -> ApplicationDetail:
    service = ApplicationService(db, runtime)
    application = run(lambda: service.change_status(current_user, application_id, payload))
    return service.detail_of(current_user, application)


@router.delete(
    "/{application_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an application with its history and documents",
    dependencies=[Depends(require_csrf), WRITE_LIMIT],
    responses=NOT_FOUND,
)
def delete_application(
    application_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: CopilotRuntimeDep
) -> Response:
    service = ApplicationService(db, runtime)
    run(lambda: service.delete(current_user, application_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
