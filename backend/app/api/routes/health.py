"""Health-check endpoints used by Docker, deployment platforms, and manual checks."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.health import DatabaseHealthResponse, HealthResponse

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/health", response_model=HealthResponse, summary="API liveness")
def health() -> HealthResponse:
    """Return ``ok`` when the API process is running. Does not touch the database."""
    settings = get_settings()
    return HealthResponse(app=settings.app_name, version=settings.app_version)


@router.get(
    "/health/db",
    response_model=DatabaseHealthResponse,
    summary="Database connectivity",
    responses={503: {"description": "Database is unreachable"}},
)
def database_health(db: Annotated[Session, Depends(get_db)]) -> DatabaseHealthResponse:
    """Run ``SELECT 1`` to confirm the database accepts queries."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        # Log the exception type only: connection errors can echo credentials from the URL.
        logger.error("Database health check failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from None
    return DatabaseHealthResponse()
