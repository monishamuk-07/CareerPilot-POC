"""User response and profile-update schemas."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.auth import NormalizedEmail
from app.schemas.validators import PASSWORD_MAX_LENGTH, normalize_full_name


def _normalize_optional_full_name(value: str | None) -> str | None:
    return None if value is None else normalize_full_name(value)


class UserRead(BaseModel):
    """Public view of a user. The password hash is deliberately absent."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str
    is_active: bool
    is_admin: bool
    created_at: datetime
    updated_at: datetime


class UserUpdate(BaseModel):
    """Fields a user may change on their own profile.

    ``extra="forbid"`` rejects attempts to set fields such as ``id`` or
    ``is_active``. Changing the email requires the current password.
    """

    model_config = ConfigDict(extra="forbid")

    full_name: Annotated[
        str | None, Field(max_length=200), AfterValidator(_normalize_optional_full_name)
    ] = None
    email: NormalizedEmail | None = None
    current_password: Annotated[
        str | None, Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    ] = None

    @model_validator(mode="after")
    def _require_a_change(self) -> "UserUpdate":
        if self.full_name is None and self.email is None:
            raise ValueError("Provide at least one field to update")
        return self
