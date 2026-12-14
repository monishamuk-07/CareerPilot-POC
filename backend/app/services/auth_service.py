"""Authentication use cases: registration, login, session validation, logout."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.models.auth_session import AuthSession
from app.models.user import User
from app.repositories.auth_session_repository import AuthSessionRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services.exceptions import (
    EmailAlreadyRegisteredError,
    InactiveUserError,
    InvalidCredentialsError,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """Everything the API layer needs to set the auth cookies."""

    user: User
    access_token: str
    csrf_token: str
    expires_at: datetime


class AuthService:
    """Coordinates users, sessions, and tokens. Owns the transaction boundaries."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)
        self._sessions = AuthSessionRepository(db)

    def register(self, data: RegisterRequest) -> IssuedSession:
        """Create an account and sign the new user in."""
        if self._users.get_by_email(data.email) is not None:
            raise EmailAlreadyRegisteredError
        user = User(
            full_name=data.full_name,
            email=data.email,
            hashed_password=security.hash_password(data.password),
        )
        try:
            self._users.add(user)
        except IntegrityError:  # concurrent registration with the same email
            self._db.rollback()
            raise EmailAlreadyRegisteredError from None
        issued = self._issue_session(user)
        logger.info("User registered: user_id=%s", user.id)
        return issued

    def login(self, data: LoginRequest) -> IssuedSession:
        """Verify credentials and start a new session."""
        user = self._users.get_by_email(data.email)
        if user is None:
            security.burn_password_check_time(data.password)
            raise InvalidCredentialsError
        if not security.verify_password(data.password, user.hashed_password):
            raise InvalidCredentialsError
        if not user.is_active:
            raise InactiveUserError
        if security.password_needs_rehash(user.hashed_password):
            user.hashed_password = security.hash_password(data.password)
        issued = self._issue_session(user)
        logger.info("User logged in: user_id=%s", user.id)
        return issued

    def resolve_session(self, access_token: str) -> AuthSession:
        """Return the live session behind a token, or raise ``InvalidTokenError``.

        The JWT alone is not trusted: the referenced session must exist, belong
        to the same user, be unrevoked and unexpired, and the user must be active.
        """
        claims = security.decode_access_token(access_token)
        auth_session = self._sessions.get(claims.session_id)
        now = datetime.now(UTC)
        if (
            auth_session is None
            or auth_session.user_id != claims.user_id
            or not auth_session.is_active_at(now)
            or not auth_session.user.is_active
        ):
            raise security.InvalidTokenError("Session is not active")
        return auth_session

    def logout(self, auth_session: AuthSession) -> None:
        """Revoke the session so its token stops working immediately."""
        self._sessions.revoke(auth_session, datetime.now(UTC))
        self._db.commit()
        logger.info("User logged out: user_id=%s", auth_session.user_id)

    def _issue_session(self, user: User) -> IssuedSession:
        session_id = uuid.uuid4()
        token, expires_at = security.create_access_token(user.id, session_id)
        self._sessions.create(session_id=session_id, user_id=user.id, expires_at=expires_at)
        self._db.commit()
        self._db.refresh(user)
        return IssuedSession(
            user=user,
            access_token=token,
            csrf_token=security.csrf_token_for_session(session_id),
            expires_at=expires_at,
        )
