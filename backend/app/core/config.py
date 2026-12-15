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

    # ---- Job discovery (Phase 4) -------------------------------------------------
    # Public ATS feeds (no credentials). Comma-separated board tokens / site names.
    # "token=Display Name" sets the company name shown for that feed.
    greenhouse_boards: str = ""
    lever_sites: str = ""
    lever_region: Literal["global", "eu"] = "global"
    # Adzuna search API (credentials from https://developer.adzuna.com).
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    adzuna_country: str = Field(default="gb", pattern=r"^[a-z]{2}$")
    adzuna_keywords: str = ""
    adzuna_location: str = ""
    adzuna_max_days_old: int = Field(default=14, ge=1, le=365)
    adzuna_max_pages: int = Field(default=2, ge=1, le=20)
    adzuna_results_per_page: int = Field(default=50, ge=1, le=50)
    # Jooble REST API (key from https://jooble.org/api/about). One key per country domain.
    jooble_api_key: SecretStr | None = None
    jooble_host: str = Field(default="jooble.org", pattern=r"^([a-z]{2}\.)?jooble\.org$")
    jooble_country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    jooble_keywords: str = ""
    jooble_location: str = ""
    jooble_max_pages: int = Field(default=1, ge=1, le=10)
    jooble_results_per_page: int = Field(default=20, ge=1, le=100)

    # Ingestion behaviour
    # "celery" queues ingestion for the worker; "inline" runs it in the API process.
    job_ingestion_mode: Literal["celery", "inline"] = "celery"
    # Scheduled ingestion through Celery beat; 0 disables the schedule.
    job_ingest_interval_minutes: int = Field(default=360, ge=0, le=60 * 24 * 7)
    job_ingest_time_limit_seconds: int = Field(default=900, ge=60, le=6 * 3600)
    job_ingest_task_max_retries: int = Field(default=2, ge=0, le=5)
    job_provider_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    job_provider_max_attempts: int = Field(default=3, ge=1, le=6)
    # Minimum pause between two requests to the same provider (simple rate limit).
    job_provider_min_interval_seconds: float = Field(default=1.0, ge=0, le=60)
    job_provider_max_response_bytes: int = Field(default=15 * 1024 * 1024, ge=64 * 1024, le=100 * 1024 * 1024)
    job_ingest_max_jobs_per_feed: int = Field(default=500, ge=1, le=10_000)
    # Search-API listings (Adzuna, Jooble) not returned again for this long are marked inactive.
    job_stale_after_days: int = Field(default=14, ge=1, le=365)
    job_manual_max_per_user: int = Field(default=200, ge=1, le=10_000)

    # ---- Embeddings and job matching (Phase 5) ------------------------------------
    # "sentence_transformers" runs a local model (no paid API). "disabled" turns
    # matching off with a clear error instead of failing at import time.
    embedding_provider: Literal["sentence_transformers", "disabled"] = "sentence_transformers"
    # Must produce 384-dimensional vectors: the pgvector columns are vector(384).
    embedding_model: str = Field(default="sentence-transformers/all-MiniLM-L6-v2", min_length=1, max_length=200)
    embedding_device: str = Field(default="cpu", pattern=r"^(cpu|cuda(:\d+)?|mps)$")
    embedding_batch_size: int = Field(default=32, ge=1, le=512)
    # Where downloaded models are cached (default: the Hugging Face cache in the user profile).
    embedding_cache_dir: Path | None = None
    # false = only use a model that is already in the cache (no download at runtime).
    embedding_allow_download: bool = True

    # "celery" runs match refreshes in the worker; "inline" in the API process (local dev).
    match_processing_mode: Literal["celery", "inline"] = "celery"
    # Score weights (each component is 0-100). They must add up to 1.
    match_weight_semantic: float = Field(default=0.6, ge=0, le=1)
    match_weight_skills: float = Field(default=0.3, ge=0, le=1)
    match_weight_experience: float = Field(default=0.1, ge=0, le=1)
    # Score used for a component that cannot be assessed (e.g. a job that states no
    # requirements). Deliberately neutral, never a perfect 100.
    match_unknown_component_score: float = Field(default=50.0, ge=0, le=100)
    # Cosine similarity mapped linearly to 0-100 between these two points.
    match_semantic_floor: float = Field(default=0.25, ge=-1, le=1)
    match_semantic_ceiling: float = Field(default=0.90, ge=-1, le=1)
    # Jobs scored per refresh: the most semantically similar active jobs.
    match_candidate_pool: int = Field(default=300, ge=1, le=5_000)
    match_task_time_limit_seconds: int = Field(default=900, ge=60, le=6 * 3600)
    match_task_max_retries: int = Field(default=2, ge=0, le=5)
    # Periodic refresh of users whose matches went stale; 0 disables it.
    match_auto_refresh_interval_minutes: int = Field(default=0, ge=0, le=60 * 24 * 7)

    # ---- ATS resume analyzer (Phase 6) --------------------------------------------
    # "celery" runs analyses in the worker; "inline" in the API process (local dev without Redis).
    ats_processing_mode: Literal["celery", "inline"] = "celery"
    # Component weights of the ATS compatibility estimate (each component is 0-100). They must add up to 1.
    ats_weight_keywords: float = Field(default=0.30, ge=0, le=1)
    ats_weight_skills: float = Field(default=0.25, ge=0, le=1)
    ats_weight_experience: float = Field(default=0.20, ge=0, le=1)
    ats_weight_relevance: float = Field(default=0.15, ge=0, le=1)
    ats_weight_structure: float = Field(default=0.10, ge=0, le=1)
    # Ceiling for a component the job description gives no basis for. The value actually
    # used is the lower of this and the required-keyword coverage, so it never rewards gaps.
    ats_unknown_component_score: float = Field(default=50.0, ge=0, le=100)
    # Pasted job descriptions: length limits in characters.
    ats_jd_min_chars: int = Field(default=150, ge=50, le=5_000)
    ats_jd_max_chars: int = Field(default=30_000, ge=1_000, le=100_000)
    # Optional AI steps. Both are skipped when LLM_PROVIDER=disabled; the rule-based analysis still runs.
    ats_ai_jd_enrichment: bool = True
    ats_ai_suggestions: bool = True
    # Characters of (contact-redacted) resume text sent to the model for suggestions.
    ats_ai_max_resume_chars: int = Field(default=12_000, ge=2_000, le=100_000)
    ats_task_time_limit_seconds: int = Field(default=300, ge=30, le=3600)
    ats_task_max_retries: int = Field(default=2, ge=0, le=5)
    # Queued or running analyses one user may have at a time.
    ats_max_active_per_user: int = Field(default=3, ge=1, le=20)

    # ---- Application copilot (Phase 7) ---------------------------------------------
    # "celery" generates drafts in the worker; "inline" in the API process (local dev without Redis).
    copilot_processing_mode: Literal["celery", "inline"] = "celery"
    # Queued or running generations one user may have at a time.
    copilot_max_active_per_user: int = Field(default=3, ge=1, le=20)
    # Versions kept per application and document kind; the oldest finished ones are deleted beyond it.
    copilot_max_versions_per_kind: int = Field(default=10, ge=1, le=50)
    # Characters of verified profile facts sent to the model (facts never include name or contact details).
    copilot_max_fact_chars: int = Field(default=12_000, ge=2_000, le=100_000)
    # Characters of the job description sent to the model.
    copilot_max_jd_chars: int = Field(default=8_000, ge=1_000, le=30_000)
    copilot_task_time_limit_seconds: int = Field(default=300, ge=30, le=3600)
    copilot_task_max_retries: int = Field(default=2, ge=0, le=5)

    @field_validator(
        "llm_base_url",
        "llm_api_key",
        "llm_model",
        "adzuna_app_id",
        "adzuna_app_key",
        "jooble_api_key",
        "jooble_country",
        "embedding_cache_dir",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        """Treat ``LLM_API_KEY=`` (an empty .env entry) as unset."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("adzuna_country", "jooble_host", mode="before")
    @classmethod
    def _lowercase(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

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

    @model_validator(mode="after")
    def _check_match_settings(self) -> "Settings":
        total = self.match_weight_semantic + self.match_weight_skills + self.match_weight_experience
        if abs(total - 1.0) > 1e-6:
            raise ValueError("MATCH_WEIGHT_SEMANTIC + MATCH_WEIGHT_SKILLS + MATCH_WEIGHT_EXPERIENCE must equal 1")
        if self.match_semantic_ceiling <= self.match_semantic_floor:
            raise ValueError("MATCH_SEMANTIC_CEILING must be greater than MATCH_SEMANTIC_FLOOR")
        return self

    @model_validator(mode="after")
    def _check_ats_settings(self) -> "Settings":
        total = (
            self.ats_weight_keywords + self.ats_weight_skills + self.ats_weight_experience
            + self.ats_weight_relevance + self.ats_weight_structure
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                "ATS_WEIGHT_KEYWORDS + ATS_WEIGHT_SKILLS + ATS_WEIGHT_EXPERIENCE + ATS_WEIGHT_RELEVANCE "
                "+ ATS_WEIGHT_STRUCTURE must equal 1"
            )
        if self.ats_jd_min_chars >= self.ats_jd_max_chars:
            raise ValueError("ATS_JD_MIN_CHARS must be smaller than ATS_JD_MAX_CHARS")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        """Return the configured CORS origins as a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance (created once per process)."""
    return Settings()  # type: ignore[call-arg]  # values are supplied by the environment
