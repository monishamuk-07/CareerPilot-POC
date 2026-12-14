"""Request schemas for registration and login."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from app.schemas.validators import (
    PASSWORD_MAX_LENGTH,
    normalize_email,
    normalize_full_name,
    validate_password_strength,
)

NormalizedEmail = Annotated[EmailStr, AfterValidator(normalize_email)]


class RegisterRequest(BaseModel):
    """Payload for creating an account."""

    model_config = ConfigDict(extra="forbid")

    full_name: Annotated[str, Field(max_length=200), AfterValidator(normalize_full_name)]
    email: NormalizedEmail
    password: Annotated[str, AfterValidator(validate_password_strength)]


class LoginRequest(BaseModel):
    """Payload for signing in. Strength rules are not re-applied to existing passwords."""

    model_config = ConfigDict(extra="forbid")

    email: NormalizedEmail
    password: Annotated[str, Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)]
