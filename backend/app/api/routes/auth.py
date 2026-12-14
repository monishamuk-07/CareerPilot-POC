"""Authentication endpoints: register, login, logout, current user."""

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.cookies import clear_auth_cookies, set_auth_cookies
from app.api.deps import CurrentAuthSession, CurrentUser, DbSession, no_store, require_csrf
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest
from app.schemas.user import UserRead
from app.services.auth_service import AuthService
from app.services.exceptions import (
    EmailAlreadyRegisteredError,
    InactiveUserError,
    InvalidCredentialsError,
)

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(no_store)])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account and sign in",
    responses={409: {"description": "Email already registered"}},
)
def register(payload: RegisterRequest, response: Response, db: DbSession) -> User:
    try:
        issued = AuthService(db).register(payload)
    except EmailAlreadyRegisteredError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="An account with this email already exists"
        ) from None
    set_auth_cookies(response, issued)
    return issued.user


@router.post(
    "/login",
    response_model=UserRead,
    summary="Sign in with email and password",
    responses={
        401: {"description": "Incorrect email or password"},
        403: {"description": "Account disabled"},
    },
)
def login(payload: LoginRequest, response: Response, db: DbSession) -> User:
    try:
        issued = AuthService(db).login(payload)
    except InvalidCredentialsError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        ) from None
    except InactiveUserError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="This account is disabled") from None
    set_auth_cookies(response, issued)
    return issued.user


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the current session",
    dependencies=[Depends(require_csrf)],
    responses={401: {"description": "Not authenticated"}, 403: {"description": "Bad CSRF token"}},
)
def logout(auth_session: CurrentAuthSession, response: Response, db: DbSession) -> None:
    AuthService(db).logout(auth_session)
    clear_auth_cookies(response)


@router.get(
    "/me",
    response_model=UserRead,
    summary="Return the signed-in user",
    responses={401: {"description": "Not authenticated"}},
)
def read_current_user(current_user: CurrentUser) -> User:
    return current_user
