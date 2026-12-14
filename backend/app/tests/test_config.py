"""Tests for typed settings and their validation rules."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_cors_origins_are_split_and_trimmed() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://u:p@localhost/db",
        jwt_secret_key="x" * 32,
        cors_origins=" http://localhost:3000 , https://app.example.com ,",
    )
    assert settings.cors_origin_list == ["http://localhost:3000", "https://app.example.com"]


def test_jwt_secret_shorter_than_32_characters_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+psycopg://u:p@localhost/db",
            jwt_secret_key="too-short",
        )


def test_invalid_app_env_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+psycopg://u:p@localhost/db",
            jwt_secret_key="x" * 32,
            app_env="staging-ish",  # type: ignore[arg-type]
        )
