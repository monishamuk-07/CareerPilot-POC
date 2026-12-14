"""User account model."""

import uuid

from sqlalchemy import Boolean, CheckConstraint, Index, String, Uuid, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class User(TimestampMixin, Base):
    """A registered CareerPilot user.

    Emails are stored lower-cased; the unique index on ``email`` therefore makes
    uniqueness case-insensitive. ``hashed_password`` holds an Argon2id hash only.
    """

    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_email", "email", unique=True),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("length(full_name) > 0", name="full_name_not_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # Operators who may trigger job ingestion. Granted only from the command line
    # (python -m app.cli set-admin), never through the API.
    is_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    def __repr__(self) -> str:  # never include the email or password hash
        return f"<User id={self.id}>"
