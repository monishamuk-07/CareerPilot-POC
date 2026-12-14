"""Local-disk storage backend for development and single-host deployments."""

import logging
import os
from pathlib import Path

from app.storage.base import StorageError, StoredObjectNotFoundError, validate_storage_key

logger = logging.getLogger(__name__)


class LocalFileStorage:
    """Stores objects as files under one private root directory.

    * Keys are validated against the server-generated format, then resolved and
      checked to stay inside the root, so ``..`` or absolute paths can never escape.
    * Files are created exclusively (never overwritten) with owner-only
      permissions where the operating system supports them.
    * The root must not be a publicly served directory.
    """

    def __init__(self, root: Path) -> None:
        self._root = Path(root).resolve()

    @property
    def root(self) -> Path:
        return self._root

    def _path_for(self, key: str) -> Path:
        validate_storage_key(key)
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root):  # defence in depth; the key regex already forbids this
            raise StorageError("Resolved path escapes the storage root")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path_for(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # O_EXCL fails if the file exists: a key collision can never overwrite another upload.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            raise StorageError("Storage key already in use") from None
        except OSError as exc:
            logger.error("Local storage write failed: %s", type(exc).__name__)
            raise StorageError("Could not write file to storage") from None

    def read(self, key: str) -> bytes:
        path = self._path_for(key)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise StoredObjectNotFoundError("Stored file not found") from None
        except OSError as exc:
            logger.error("Local storage read failed: %s", type(exc).__name__)
            raise StorageError("Could not read file from storage") from None

    def delete(self, key: str) -> None:
        path = self._path_for(key)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.error("Local storage delete failed: %s", type(exc).__name__)
            raise StorageError("Could not delete file from storage") from None

    def exists(self, key: str) -> bool:
        return self._path_for(key).is_file()
