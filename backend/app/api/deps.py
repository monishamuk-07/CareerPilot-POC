"""Shared FastAPI dependencies: database session, current user, CSRF, caching headers.

The authenticated user is always derived from the verified access token and
its server-side session. Request bodies and query strings never decide who
the caller is.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.cookies import ACCESS_COOKIE_NAME, CSRF_HEADER_NAME
from app.core.database import get_db
from app.core.security import InvalidTokenError, csrf_token_matches
from app.models.auth_session import AuthSession
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.resume_runtime import ResumeRuntime, get_resume_runtime

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

DbSession = Annotated[Session, Depends(get_db)]


def get_current_auth_session(request: Request, db: DbSession) -> AuthSession:
    """Resolve the caller's live session from the HttpOnly access cookie."""
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        return AuthService(db).resolve_session(token)
    except InvalidTokenError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session"
        ) from None


CurrentAuthSession = Annotated[AuthSession, Depends(get_current_auth_session)]


def get_current_user(auth_session: CurrentAuthSession) -> User:
    """Return the user who owns the verified session."""
    return auth_session.user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_csrf(request: Request, auth_session: CurrentAuthSession) -> None:
    """Reject state-changing requests that lack the session's CSRF token.

    Authentication runs first, so an anonymous caller gets 401 rather than 403.
    """
    if request.method in SAFE_METHODS:
        return
    if not csrf_token_matches(auth_session.id, request.headers.get(CSRF_HEADER_NAME)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Missing or invalid CSRF token")


def no_store(response: Response) -> None:
    """Stop browsers and proxies from caching responses that contain personal data."""
    response.headers["Cache-Control"] = "no-store"


ResumeRuntimeDep = Annotated[ResumeRuntime, Depends(get_resume_runtime)]
