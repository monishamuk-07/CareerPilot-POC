"""Resume endpoints. Every route is scoped to the signed-in user.

A resume id that belongs to someone else returns 404, exactly like an id that
does not exist, so ids cannot be probed.
"""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)

from app.api.deps import CurrentUser, DbSession, ResumeRuntimeDep, no_store, require_csrf
from app.parsers.file_validation import CANONICAL_MIME, UploadValidationError
from app.schemas.resume import (
    ResumeExtractionRead,
    ResumeList,
    ResumeRead,
    ResumeStatusRead,
    UploadPolicyRead,
)
from app.services.resume_dispatch import dispatch_resume_processing
from app.services.resume_service import (
    ExtractionNotReadyError,
    ResumeBusyError,
    ResumeLimitError,
    ResumeNotFoundError,
    ResumeNotRetryableError,
    ResumePendingLimitError,
    ResumeService,
    ResumeStorageError,
)

router = APIRouter(prefix="/resumes", tags=["resumes"], dependencies=[Depends(no_store)])

_NOT_FOUND = {404: {"description": "Resume not found"}}


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="Resume not found")


@router.get("/upload-policy", response_model=UploadPolicyRead, summary="Upload limits and accepted types")
def upload_policy(_: CurrentUser, runtime: ResumeRuntimeDep) -> UploadPolicyRead:
    settings = runtime.settings
    return UploadPolicyRead(
        max_upload_bytes=settings.resume_max_upload_bytes,
        max_pages=settings.resume_max_pages,
        accepted_extensions=[".pdf", ".docx"],
        accepted_mime_types=sorted(CANONICAL_MIME.values()),
        ai_extraction_enabled=settings.llm_provider != "disabled",
    )


@router.post(
    "/upload",
    response_model=ResumeRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a PDF or DOCX resume and queue it for processing",
    dependencies=[Depends(require_csrf)],
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Missing or invalid CSRF token"},
        409: {"description": "Resume limit reached"},
        413: {"description": "File too large"},
        415: {"description": "Unsupported file type"},
        422: {"description": "Empty, damaged, encrypted, or otherwise unreadable file"},
        429: {"description": "Too many resumes are already processing"},
    },
)
def upload_resume(
    current_user: CurrentUser,
    db: DbSession,
    runtime: ResumeRuntimeDep,
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File(description="PDF or DOCX resume")],
) -> ResumeRead:
    max_bytes = runtime.settings.resume_max_upload_bytes
    data = file.file.read(max_bytes + 1)  # never read more than the limit allows
    service = ResumeService(db, runtime)
    try:
        resume = service.upload(current_user, data, file.filename, file.content_type)
    except UploadValidationError as exc:
        if exc.is_size_error:
            code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
        elif exc.is_type_error:
            code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        else:
            code = status.HTTP_422_UNPROCESSABLE_ENTITY
        raise HTTPException(code, detail=exc.message) from None
    except ResumeLimitError:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="You have reached the maximum number of stored resumes. Delete an older one first.",
        ) from None
    except ResumePendingLimitError:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Several resumes are still being processed. Wait for them to finish and try again.",
        ) from None
    except ResumeStorageError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="The file could not be stored. Please try again."
        ) from None
    finally:
        file.file.close()

    dispatch_resume_processing(runtime, resume.id, background_tasks)
    db.refresh(resume)
    return service.to_read(resume, has_extraction=False, source_id=None)


@router.get("", response_model=ResumeList, summary="List your resumes, newest first")
def list_resumes(current_user: CurrentUser, db: DbSession, runtime: ResumeRuntimeDep) -> ResumeList:
    items = ResumeService(db, runtime).list(current_user)
    return ResumeList(items=items, total=len(items))


@router.get("/{resume_id}", response_model=ResumeRead, summary="Get one resume", responses=_NOT_FOUND)
def get_resume(
    resume_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: ResumeRuntimeDep
) -> ResumeRead:
    try:
        return ResumeService(db, runtime).read(current_user, resume_id)
    except ResumeNotFoundError:
        raise _not_found() from None


@router.get(
    "/{resume_id}/status",
    response_model=ResumeStatusRead,
    summary="Processing status (poll until completed, needs_review, or failed)",
    responses=_NOT_FOUND,
)
def get_resume_status(
    resume_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: ResumeRuntimeDep
) -> ResumeStatusRead:
    try:
        return ResumeService(db, runtime).status(current_user, resume_id)
    except ResumeNotFoundError:
        raise _not_found() from None


@router.get(
    "/{resume_id}/profile",
    response_model=ResumeExtractionRead,
    summary="The AI-extracted profile for this resume (before your edits)",
    responses={404: {"description": "Resume not found or not processed yet"}},
)
def get_resume_profile(
    resume_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: ResumeRuntimeDep
) -> ResumeExtractionRead:
    try:
        return ResumeService(db, runtime).extraction(current_user, resume_id)
    except ResumeNotFoundError:
        raise _not_found() from None
    except ExtractionNotReadyError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="No extracted profile is available for this resume yet"
        ) from None


@router.get(
    "/{resume_id}/download",
    summary="Download the original file",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}, CANONICAL_MIME["docx"]: {}}}, **_NOT_FOUND},
)
def download_resume(
    resume_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: ResumeRuntimeDep
) -> Response:
    try:
        stored = ResumeService(db, runtime).download(current_user, resume_id)
    except ResumeNotFoundError:
        raise _not_found() from None
    except ResumeStorageError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="The stored file is not available") from None
    ascii_name = stored.filename.encode("ascii", "ignore").decode().replace('"', "").replace("\\", "") or "resume"
    return Response(
        content=stored.content,
        media_type=stored.mime_type,
        headers={
            # Always a download, never rendered inline on our origin.
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(stored.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/{resume_id}/retry",
    response_model=ResumeRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a failed or stalled resume for processing again",
    dependencies=[Depends(require_csrf)],
    responses={**_NOT_FOUND, 409: {"description": "This resume cannot be retried"}},
)
def retry_resume(
    resume_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
    runtime: ResumeRuntimeDep,
    background_tasks: BackgroundTasks,
) -> ResumeRead:
    service = ResumeService(db, runtime)
    try:
        resume = service.prepare_retry(current_user, resume_id)
    except ResumeNotFoundError:
        raise _not_found() from None
    except ResumeNotRetryableError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This resume cannot be processed again. Upload a new file instead."
        ) from None
    dispatch_resume_processing(runtime, resume.id, background_tasks)
    return service.read(current_user, resume.id)


@router.delete(
    "/{resume_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a resume, its stored file, and its extracted data",
    dependencies=[Depends(require_csrf)],
    responses={**_NOT_FOUND, 409: {"description": "The resume is being processed"}},
)
def delete_resume(
    resume_id: uuid.UUID, current_user: CurrentUser, db: DbSession, runtime: ResumeRuntimeDep
) -> None:
    try:
        ResumeService(db, runtime).delete(current_user, resume_id)
    except ResumeNotFoundError:
        raise _not_found() from None
    except ResumeBusyError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This resume is being processed. Try again when it has finished."
        ) from None
