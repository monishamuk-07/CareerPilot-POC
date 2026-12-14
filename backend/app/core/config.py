"""Typed application settings.

All configuration comes from environment variables. For local development the
values are read from the project-root ``.env`` file (copy ``.env.example``).
Real secrets must never be committed.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> core -> app -> backend -> project root
PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]
ENV_FILE: Path = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """Strongly typed runtime settings for the API and the Celery worker."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application metadata
    app_name: str = "CareerPilot API"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Infrastructure
    database_url: str = Field(
        ...,
        description="SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@localhost:5432/careerpilot",
    )
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Authentication
    jwt_secret_key: str = Field(..., min_length=32)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=5, le=60 * 24 * 7)
    # Secure cookies are only sent over HTTPS. Set COOKIE_SECURE=false for plain-HTTP local development.
    cookie_secure: bool = True
    cookie_samesite: Literal["lax", "strict"] = "lax"

    # Comma-separated list of browser origins allowed to call the API
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return the configured CORS origins as a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance (created once per process)."""
    return Settings()  # type: ignore[call-arg]  # values are supplied by the environment
