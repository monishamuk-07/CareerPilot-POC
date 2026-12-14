"""Private file storage for uploaded documents.

Callers depend on the ``FileStorage`` interface only, so the local-disk backend
used in development can be replaced by cloud object storage (S3, GCS, Azure
Blob) without touching the services that store or read resumes.
"""

from app.storage.base import FileStorage, StorageError, StorageKeyError, StoredObjectNotFoundError
from app.storage.factory import get_resume_storage
from app.storage.local import LocalFileStorage

__all__ = [
    "FileStorage",
    "LocalFileStorage",
    "StorageError",
    "StorageKeyError",
    "StoredObjectNotFoundError",
    "get_resume_storage",
]
