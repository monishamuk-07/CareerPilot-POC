"""Database access for users. Contains no business rules."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User


class UserRepository:
    """Query and persist ``User`` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self._session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        """Look up a user by an already-normalised (lower-case) email."""
        return self._session.scalar(select(User).where(User.email == email))

    def add(self, user: User) -> User:
        """Stage a new user and flush so database constraints are checked now."""
        self._session.add(user)
        self._session.flush()
        return user
