"""Build the configured storage backend."""

from functools import lru_cache

from app.core.config import get_settings
from app.storage.base import FileStorage
from app.storage.local import LocalFileStorage


@lru_cache
def get_resume_storage() -> FileStorage:
    """Return the process-wide storage for uploaded resumes."""
    settings = get_settings()
    if settings.resume_storage_backend == "local":
        return LocalFileStorage(settings.resume_storage_dir)
    raise RuntimeError(f"Unsupported storage backend: {settings.resume_storage_backend}")
