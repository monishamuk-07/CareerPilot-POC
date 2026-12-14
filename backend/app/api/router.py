"""Aggregates all versioned API routers under ``/api/v1``."""

from fastapi import APIRouter

from app.api.routes import health

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
