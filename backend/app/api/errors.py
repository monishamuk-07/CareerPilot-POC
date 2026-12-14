"""Exception handlers that keep error responses safe.

FastAPI's default 422 response echoes the submitted value of every invalid
field (``input``). For a login or registration form that includes the
password, so it is stripped here. Only the location, message, and error type
are returned.
"""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_SAFE_ERROR_KEYS = ("loc", "msg", "type")


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return validation errors without the rejected input values."""
    assert isinstance(exc, RequestValidationError)
    errors = [
        {key: error[key] for key in _SAFE_ERROR_KEYS if key in error} for error in exc.errors()
    ]
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": errors})


def register_exception_handlers(application: FastAPI) -> None:
    """Attach the project's exception handlers to the application."""
    application.add_exception_handler(RequestValidationError, validation_exception_handler)
