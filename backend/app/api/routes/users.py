"""Endpoints for the signed-in user's own profile.

There is no ``/users/{id}`` route: a user can only ever address themselves.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.models.user import User
from app.schemas.user import UserRead, UserUpdate
from app.services.exceptions import (
    CurrentPasswordRequiredError,
    EmailAlreadyRegisteredError,
    IncorrectCurrentPasswordError,
)
from app.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(no_store)])


@router.patch(
    "/me",
    response_model=UserRead,
    summary="Update the signed-in user's profile",
    dependencies=[Depends(require_csrf)],
    responses={
        400: {"description": "Current password required to change email"},
        401: {"description": "Not authenticated"},
        403: {"description": "Bad CSRF token or incorrect current password"},
        409: {"description": "Email already registered"},
    },
)
def update_current_user(changes: UserUpdate, current_user: CurrentUser, db: DbSession) -> User:
    try:
        return UserService(db).update_profile(current_user, changes)
    except CurrentPasswordRequiredError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Enter your current password to change your email",
        ) from None
    except IncorrectCurrentPasswordError:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Current password is incorrect"
        ) from None
    except EmailAlreadyRegisteredError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="An account with this email already exists"
        ) from None
