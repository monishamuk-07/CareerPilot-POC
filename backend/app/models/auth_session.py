"""Server-side login sessions.

Every access token references one row here. Logging out sets ``revoked_at``,
which invalidates the token immediately even though its JWT expiry has not
passed yet.
"""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.types import UTCDateTime
from app.models.user import User


class AuthSession(Base):
    """One authenticated browser session belonging to a user."""

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    user: Mapped[User] = relationship(lazy="joined")

    def is_active_at(self, moment: datetime) -> bool:
        """Return True when the session is neither revoked nor expired at ``moment``."""
        return self.revoked_at is None and self.expires_at > moment

    def __repr__(self) -> str:
        return f"<AuthSession id={self.id} user_id={self.user_id}>"
