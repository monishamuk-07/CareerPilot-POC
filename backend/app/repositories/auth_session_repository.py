"""Database access for server-side login sessions."""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.auth_session import AuthSession


class AuthSessionRepository:
    """Create, load, and revoke ``AuthSession`` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(
        self, session_id: uuid.UUID, user_id: uuid.UUID, expires_at: datetime
    ) -> AuthSession:
        """Stage a session whose id is already embedded in the issued access token."""
        auth_session = AuthSession(id=session_id, user_id=user_id, expires_at=expires_at)
        self._session.add(auth_session)
        self._session.flush()
        return auth_session

    def get(self, session_id: uuid.UUID) -> AuthSession | None:
        return self._session.get(AuthSession, session_id)

    def revoke(self, auth_session: AuthSession, revoked_at: datetime) -> None:
        if auth_session.revoked_at is None:
            auth_session.revoked_at = revoked_at
            self._session.flush()
