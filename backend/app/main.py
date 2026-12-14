"""FastAPI application factory and ASGI entry point.

Run locally from the ``backend`` folder with:
    uvicorn app.main:app --reload
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.cookies import CSRF_HEADER_NAME
from app.api.errors import register_exception_handlers
from app.api.middleware import UploadSizeLimitMiddleware
from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    """Build the FastAPI application with middleware and routers attached."""
    settings = get_settings()
    configure_logging(settings.log_level)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs",
        redoc_url=None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", CSRF_HEADER_NAME],
    )
    # Rejects oversized uploads before the multipart body is buffered or spooled to disk.
    application.add_middleware(
        UploadSizeLimitMiddleware,
        path="/api/v1/resumes/upload",
        max_file_bytes=settings.resume_max_upload_bytes,
    )
    register_exception_handlers(application)
    application.include_router(api_router)
    return application


app = create_app()
