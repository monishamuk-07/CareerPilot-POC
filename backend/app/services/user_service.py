"""Profile management for the authenticated user."""

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserUpdate
from app.services.exceptions import (
    CurrentPasswordRequiredError,
    EmailAlreadyRegisteredError,
    IncorrectCurrentPasswordError,
)

logger = logging.getLogger(__name__)


class UserService:
    """Use cases that change a user's own profile."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    def update_profile(self, user: User, changes: UserUpdate) -> User:
        """Apply allowed changes to ``user``, which always comes from the verified session."""
        if changes.full_name is not None:
            user.full_name = changes.full_name

        if changes.email is not None and changes.email != user.email:
            if changes.current_password is None:
                raise CurrentPasswordRequiredError
            if not security.verify_password(changes.current_password, user.hashed_password):
                raise IncorrectCurrentPasswordError
            existing = self._users.get_by_email(changes.email)
            if existing is not None and existing.id != user.id:
                raise EmailAlreadyRegisteredError
            user.email = changes.email

        try:
            self._db.commit()
        except IntegrityError:  # another account claimed the email concurrently
            self._db.rollback()
            raise EmailAlreadyRegisteredError from None
        self._db.refresh(user)
        logger.info("Profile updated: user_id=%s", user.id)
        return user
