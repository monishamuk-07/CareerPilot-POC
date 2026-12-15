"""Drafts for an application: cover letters, outreach messages and interview preparation (Phase 7).

Drafts are generated in the background from verified profile facts and checked
before they are shown. They are for the user to review, edit and send
themselves: CareerPilot never sends messages or submits applications.
"""

import uuid
from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.api.routes.applications import CopilotRuntimeDep, limit
from app.api.routes.applications import run as run_tracker
from app.copilot.export import EXPORTERS, MEDIA_TYPES
from app.schemas.application_document import (
    DocumentAccepted,
    DocumentEdit,
    DocumentList,
    DocumentListParams,
    DocumentRead,
    DocumentRequest,
    ExportFormat,
)
from app.services.copilot_dispatch import CopilotQueueUnavailableError, dispatch_document
from app.services.copilot_inputs import DraftInputError
from app.services.copilot_runtime import CopilotRuntime
from app.services.document_service import (
    DocumentBusyError,
    DocumentNotFoundError,
    DocumentNotReadyError,
    DocumentNotRetryableError,
    DocumentService,
    InvalidDraftRequest,
    TooManyActiveDraftsError,
)

router = APIRouter(prefix="/applications/{application_id}/documents", tags=["application documents"],
                   dependencies=[Depends(no_store)])
T = TypeVar("T")
NOT_FOUND = {404: {"description": "Application or document not found"}}
GENERATE_LIMIT = limit("applications:generate", 30, 3600)
WRITE_LIMIT = limit("applications:write", 60, 60)
READ_LIMIT = limit("applications:read", 120, 60)


def _run(action: Callable[[], T]) -> T:
    def inner() -> T:
        try:
            return action()
        except DocumentNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found") from None
        except DraftInputError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.message) from None
        except InvalidDraftRequest as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message) from None
        except TooManyActiveDraftsError:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                detail="You already have several drafts being written. Wait for one to finish.",
                                headers={"Retry-After": "30"}) from None
        except DocumentBusyError:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="This draft is being written; try again shortly.") from None
        except DocumentNotRetryableError:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="This draft cannot be retried.") from None
        except DocumentNotReadyError:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="This draft has no text yet.") from None

    return run_tracker(inner)


def _queue(runtime: CopilotRuntime, document_id: uuid.UUID, background_tasks: BackgroundTasks) -> None:
    try:
        dispatch_document(runtime, document_id, background_tasks)
    except CopilotQueueUnavailableError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The background worker queue is unavailable") from None


@router.post(
    "",
    response_model=DocumentAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Write a new draft (cover letter, LinkedIn or email outreach, interview preparation) in the background",
    dependencies=[Depends(require_csrf), GENERATE_LIMIT],
    responses={
        404: {"description": "Application not found"},
        409: {"description": "No job description or no profile facts to write from"},
        422: {"description": "Invalid options (for example, a focus skill your profile does not show)"},
        429: {"description": "Too many requests or drafts in progress"},
        503: {"description": "Background queue unavailable"},
    },
)
def request_document(
    application_id: uuid.UUID, payload: DocumentRequest, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep, background_tasks: BackgroundTasks,
) -> DocumentAccepted:
    service = DocumentService(db, runtime)
    document, created = _run(lambda: service.request(current_user, application_id, payload))
    if created:
        _queue(runtime, document.id, background_tasks)
    return DocumentAccepted(document=service.read_of(current_user, document), created=created,
                            mode=runtime.settings.copilot_processing_mode)


@router.get("", response_model=DocumentList, summary="Drafts of this application, newest first",
            dependencies=[READ_LIMIT], responses=NOT_FOUND)
def list_documents(
    application_id: uuid.UUID, params: Annotated[DocumentListParams, Query()], current_user: CurrentUser,
    db: DbSession, runtime: CopilotRuntimeDep,
) -> DocumentList:
    service = DocumentService(db, runtime)
    return DocumentList(items=_run(lambda: service.list_documents(current_user, application_id, params.kind)))


@router.get("/{document_id}", response_model=DocumentRead, summary="One draft with the facts it is based on",
            dependencies=[READ_LIMIT], responses=NOT_FOUND)
def get_document(
    application_id: uuid.UUID, document_id: uuid.UUID, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep,
) -> DocumentRead:
    service = DocumentService(db, runtime)
    return _run(lambda: service.read(current_user, application_id, document_id))


@router.patch("/{document_id}", response_model=DocumentRead, summary="Save your own edits (or discard them)",
              dependencies=[Depends(require_csrf), WRITE_LIMIT],
              responses={**NOT_FOUND, 409: {"description": "The draft has no text yet"}})
def edit_document(
    application_id: uuid.UUID, document_id: uuid.UUID, payload: DocumentEdit, current_user: CurrentUser,
    db: DbSession, runtime: CopilotRuntimeDep,
) -> DocumentRead:
    service = DocumentService(db, runtime)
    document = _run(lambda: service.edit(current_user, application_id, document_id, payload))
    return service.read_of(current_user, document)


@router.post("/{document_id}/retry", response_model=DocumentAccepted, status_code=status.HTTP_202_ACCEPTED,
             summary="Retry a failed or stalled draft", dependencies=[Depends(require_csrf), GENERATE_LIMIT],
             responses={**NOT_FOUND, 409: {"description": "The draft cannot be retried"},
                        503: {"description": "Queue unavailable"}})
def retry_document(
    application_id: uuid.UUID, document_id: uuid.UUID, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep, background_tasks: BackgroundTasks,
) -> DocumentAccepted:
    service = DocumentService(db, runtime)
    document = _run(lambda: service.retry(current_user, application_id, document_id))
    _queue(runtime, document.id, background_tasks)
    return DocumentAccepted(document=service.read_of(current_user, document), created=True,
                            mode=runtime.settings.copilot_processing_mode)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete one draft version",
               dependencies=[Depends(require_csrf), WRITE_LIMIT],
               responses={**NOT_FOUND, 409: {"description": "The draft is being written"}})
def delete_document(
    application_id: uuid.UUID, document_id: uuid.UUID, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep,
) -> Response:
    service = DocumentService(db, runtime)
    _run(lambda: service.delete(current_user, application_id, document_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{document_id}/export",
    response_class=Response,
    summary="Download the draft (your edited text if any) as txt, docx or pdf",
    dependencies=[limit("applications:export", 30, 60)],
    responses={200: {"content": {media: {} for media in MEDIA_TYPES.values()}}, **NOT_FOUND,
               409: {"description": "The draft has no text yet"}},
)
def export_document(
    application_id: uuid.UUID, document_id: uuid.UUID, current_user: CurrentUser, db: DbSession,
    runtime: CopilotRuntimeDep, format: Annotated[ExportFormat, Query()] = "txt",  # noqa: A002
) -> Response:
    service = DocumentService(db, runtime)
    detail, text = _run(lambda: service.export_text(current_user, application_id, document_id))
    filename = f"{detail.kind.replace('_', '-')}-v{detail.version}-{service.now().strftime('%Y-%m-%d')}.{format}"
    return Response(
        content=EXPORTERS[format](text),
        media_type=MEDIA_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff",
                 "Cache-Control": "no-store"},
    )
