"""Authentication cookie names and helpers.

- ``cp_access``: the JWT. HttpOnly, so page scripts can never read it.
- ``cp_csrf``: the CSRF token. Readable by the frontend, which echoes it in the
  ``X-CSRF-Token`` header on state-changing requests.
"""

from datetime import UTC, datetime

from fastapi import Response

from app.core.config import get_settings
from app.services.auth_service import IssuedSession

ACCESS_COOKIE_NAME = "cp_access"
CSRF_COOKIE_NAME = "cp_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
COOKIE_PATH = "/"


def set_auth_cookies(response: Response, issued: IssuedSession) -> None:
    """Attach the access and CSRF cookies for a freshly issued session."""
    settings = get_settings()
    max_age = max(0, int((issued.expires_at - datetime.now(UTC)).total_seconds()))
    common = {
        "max_age": max_age,
        "expires": issued.expires_at,
        "path": COOKIE_PATH,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
    }
    response.set_cookie(ACCESS_COOKIE_NAME, issued.access_token, httponly=True, **common)
    response.set_cookie(CSRF_COOKIE_NAME, issued.csrf_token, httponly=False, **common)


def clear_auth_cookies(response: Response) -> None:
    """Remove both auth cookies from the browser."""
    settings = get_settings()
    for name, http_only in ((ACCESS_COOKIE_NAME, True), (CSRF_COOKIE_NAME, False)):
        response.delete_cookie(
            name,
            path=COOKIE_PATH,
            secure=settings.cookie_secure,
            httponly=http_only,
            samesite=settings.cookie_samesite,
        )
