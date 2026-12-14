"""Typed application settings.

All configuration comes from environment variables. For local development the
values are read from the project-root ``.env`` file (copy ``.env.example``).
Real secrets must never be committed.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> core -> app -> backend -> project root
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]
PROJECT_ROOT: Path = BACKEND_DIR.parent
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

    # Resume uploads and storage
    resume_storage_backend: Literal["local"] = "local"
    # Private directory for uploaded files. Never inside frontend/public or any served folder.
    resume_storage_dir: Path = Field(default=BACKEND_DIR / "storage" / "resumes")
    resume_max_upload_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)
    resume_max_pages: int = Field(default=20, ge=1, le=100)
    # Upper bound on extracted text kept per resume (characters).
    resume_max_text_chars: int = Field(default=100_000, ge=1_000, le=1_000_000)
    resume_max_pending_per_user: int = Field(default=3, ge=1, le=50)
    resume_max_per_user: int = Field(default=50, ge=1, le=10_000)

    # Resume processing: "celery" queues work for the worker; "inline" runs it in the
    # API process after the response is sent (local development without Redis).
    resume_processing_mode: Literal["celery", "inline"] = "celery"
    resume_task_time_limit_seconds: int = Field(default=300, ge=30, le=3600)

    # LLM provider used for structured extraction. "disabled" keeps uploads and text
    # extraction working but marks AI extraction as not configured.
    llm_provider: Literal["disabled", "openai_compatible", "ollama"] = "disabled"
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model: str | None = None
    llm_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    # Total attempts per resume, including retries after invalid output or provider errors.
    llm_max_attempts: int = Field(default=3, ge=1, le=5)
    # Characters of resume text sent to the model (longer text is truncated).
    llm_max_input_chars: int = Field(default=24_000, ge=2_000, le=200_000)
    # OpenAI-compatible only: "json_object" (widely supported), "json_schema" (strict
    # structured outputs), or "none" for servers that support neither.
    llm_json_mode: Literal["json_object", "json_schema", "none"] = "json_object"

    @field_validator("llm_base_url", "llm_api_key", "llm_model", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        """Treat ``LLM_API_KEY=`` (an empty .env entry) as unset."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _check_llm_settings(self) -> "Settings":
        if self.llm_provider == "disabled":
            return self
        if self.llm_provider == "ollama" and self.llm_base_url is None:
            self.llm_base_url = "http://localhost:11434"
        if self.llm_base_url is None:
            raise ValueError("LLM_BASE_URL is required when LLM_PROVIDER is openai_compatible")
        if not self.llm_base_url.startswith(("http://", "https://")):
            raise ValueError("LLM_BASE_URL must start with http:// or https://")
        if self.llm_model is None:
            raise ValueError("LLM_MODEL is required when an LLM provider is enabled")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Return the configured CORS origins as a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance (created once per process)."""
    return Settings()  # type: ignore[call-arg]  # values are supplied by the environment
