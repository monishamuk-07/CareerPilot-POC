"""ATS resume analyzer for the signed-in user.

There is no route that takes a user id: every query is scoped to the current
user, and another user's analysis, resume, or private job returns 404 exactly
like a missing one. The score is an independent ATS compatibility estimate, not
an employer's ATS score.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.ats.jd_analysis import InvalidJobDescription
from app.ats.report import render_report_pdf
from app.core.rate_limit import rate_limiter
from app.schemas.ats import AnalysisDetail, AnalysisList, AnalysisListParams, AnalyzeAccepted, AnalyzeRequest
from app.services.ats_dispatch import AtsQueueUnavailableError, dispatch_analysis
from app.services.ats_inputs import AnalysisInputError
from app.services.ats_runtime import AtsRuntime, get_ats_runtime
from app.services.ats_service import (
    AnalysisBusyError,
    AnalysisNotFoundError,
    AnalysisNotReadyError,
    AnalysisNotRetryableError,
    AtsService,
    JobNotFoundError,
    ResumeNotFoundError,
    TooManyActiveAnalysesError,
)

router = APIRouter(prefix="/ats", tags=["ats"], dependencies=[Depends(no_store)])

AtsRuntimeDep = Annotated[AtsRuntime, Depends(get_ats_runtime)]
NOT_FOUND = {404: {"description": "Analysis not found"}}


def _limit(bucket: str, limit: int, window_seconds: float):  # type: ignore[no-untyped-def]
    def dependency(current_user: CurrentUser) -> None:
        rate_limiter.check(bucket, str(current_user.id), limit, window_seconds)

    return Depends(dependency)


def _queue(runtime: AtsRuntime, analysis_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
    try:
        dispatch_analysis(runtime, analysis_id, background_tasks)
    except AtsQueueUnavailableError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="The background worker queue is unavailable"
        ) from None


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="Analysis not found")


def _accepted(service: AtsService, user: CurrentUser, runtime: AtsRuntime, request_fn,  # type: ignore[no-untyped-def]
              background_tasks: BackgroundTasks) -> AnalyzeAccepted:
    try:
        analysis, created = request_fn()
    except ResumeNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Resume not found") from None
    except JobNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Job not found") from None
    except AnalysisNotFoundError:
        raise _not_found() from None
    except InvalidJobDescription as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message) from None
    except AnalysisInputError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.message) from None
    except TooManyActiveAnalysesError:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You already have several analyses in progress. Wait for one to finish.",
            headers={"Retry-After": "30"},
        ) from None
    if created:
        _queue(runtime, analysis.id, background_tasks)
    return AnalyzeAccepted(
        analysis=service.summary_read(user, analysis), created=created, mode=runtime.settings.ats_processing_mode
    )


@router.post(
    "/analyze",
    response_model=AnalyzeAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Analyse one of your resumes against a job (in the background)",
    dependencies=[Depends(require_csrf), _limit("ats:analyze", 20, 3600)],
    responses={
        403: {"description": "Bad CSRF token"},
        404: {"description": "Resume or job not found"},
        409: {"description": "The resume cannot be analysed (still processing, scanned, unreadable)"},
        422: {"description": "Invalid request or job description"},
        429: {"description": "Too many requests or analyses in progress"},
        503: {"description": "Background queue unavailable"},
    },
)
def analyze(
    payload: AnalyzeRequest, current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep,
    background_tasks: BackgroundTasks,
) -> AnalyzeAccepted:
    service = AtsService(db, runtime)
    return _accepted(service, current_user, runtime, lambda: service.request(current_user, payload), background_tasks)


@router.get(
    "/analyses",
    response_model=AnalysisList,
    summary="Your analysis history, newest first",
    dependencies=[_limit("ats:read", 120, 60)],
    responses={422: {"description": "Invalid query parameters"}},
)
def list_analyses(
    params: Annotated[AnalysisListParams, Query()], current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep
) -> AnalysisList:
    return AtsService(db, runtime).list_analyses(current_user, params)


@router.get(
    "/analyses/{analysis_id}",
    response_model=AnalysisDetail,
    summary="One analysis with its full explanation",
    dependencies=[_limit("ats:read", 120, 60)],
    responses=NOT_FOUND,
)
def get_analysis(
    analysis_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep
) -> AnalysisDetail:
    try:
        return AtsService(db, runtime).get(current_user, analysis_id)
    except AnalysisNotFoundError:
        raise _not_found() from None


@router.get(
    "/analyses/{analysis_id}/report",
    response_class=Response,
    summary="Download the analysis as a PDF report",
    dependencies=[_limit("ats:report", 30, 60)],
    responses={200: {"content": {"application/pdf": {}}}, 409: {"description": "The analysis has not succeeded"},
               **NOT_FOUND},
)
def download_report(
    analysis_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep
) -> Response:
    service = AtsService(db, runtime)
    try:
        detail = service.report_detail(current_user, analysis_id)
    except AnalysisNotFoundError:
        raise _not_found() from None
    except AnalysisNotReadyError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The analysis has no result to report yet") from None
    content = render_report_pdf(detail, service.now())
    filename = f"ats-report-{service.now().strftime('%Y-%m-%d')}-{str(analysis_id)[:8]}.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/analyses/{analysis_id}/retry",
    response_model=AnalyzeAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry a failed or stalled analysis",
    dependencies=[Depends(require_csrf), _limit("ats:retry", 10, 3600)],
    responses={409: {"description": "The analysis cannot be retried"}, 503: {"description": "Queue unavailable"},
               **NOT_FOUND},
)
def retry_analysis(
    analysis_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep,
    background_tasks: BackgroundTasks,
) -> AnalyzeAccepted:
    service = AtsService(db, runtime)
    try:
        analysis = service.retry(current_user, analysis_id)
    except AnalysisNotFoundError:
        raise _not_found() from None
    except AnalysisNotRetryableError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This analysis cannot be retried") from None
    except AnalysisBusyError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="An identical analysis is already in progress") from None
    _queue(runtime, analysis.id, background_tasks)
    return AnalyzeAccepted(
        analysis=service.summary_read(current_user, analysis), created=True, mode=runtime.settings.ats_processing_mode
    )


@router.post(
    "/analyses/{analysis_id}/rerun",
    response_model=AnalyzeAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Analyse the same resume and job again (new history entry)",
    dependencies=[Depends(require_csrf), _limit("ats:analyze", 20, 3600)],
    responses={409: {"description": "The inputs can no longer be analysed"}, **NOT_FOUND},
)
def rerun_analysis(
    analysis_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep,
    background_tasks: BackgroundTasks,
) -> AnalyzeAccepted:
    service = AtsService(db, runtime)
    return _accepted(
        service, current_user, runtime, lambda: service.rerun(current_user, analysis_id), background_tasks
    )


@router.delete(
    "/analyses/{analysis_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one analysis and its results",
    dependencies=[Depends(require_csrf), _limit("ats:write", 60, 60)],
    responses={409: {"description": "The analysis is running"}, **NOT_FOUND},
)
def delete_analysis(
    analysis_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: AtsRuntimeDep
) -> Response:
    try:
        AtsService(db, runtime).delete(current_user, analysis_id)
    except AnalysisNotFoundError:
        raise _not_found() from None
    except AnalysisBusyError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The analysis is running; try again shortly") from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
