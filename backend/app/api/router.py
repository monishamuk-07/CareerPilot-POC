"""Aggregates all versioned API routers under ``/api/v1``."""

from fastapi import APIRouter

from app.api.routes import application_documents, applications, ats, auth, health, jobs, matches, profiles, resumes, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(resumes.router)
api_router.include_router(profiles.router)
api_router.include_router(jobs.router)
api_router.include_router(matches.router)
api_router.include_router(ats.router)
api_router.include_router(applications.router)
api_router.include_router(application_documents.router)
