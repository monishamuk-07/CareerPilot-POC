"""Tests for the private local storage backend."""

import uuid
from pathlib import Path

import pytest

from app.storage import LocalFileStorage, StorageError, StorageKeyError, StoredObjectNotFoundError
from app.storage.base import new_storage_key, validate_storage_key


def test_keys_are_server_generated_and_unique() -> None:
    user_id = uuid.uuid4()
    keys = {new_storage_key(user_id, "pdf") for _ in range(100)}

    assert len(keys) == 100
    assert all(key.startswith(f"{user_id}/") and key.endswith(".pdf") for key in keys)


@pytest.mark.parametrize(
    "key",
    [
        "../../etc/passwd",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        f"{uuid.uuid4()}/../../x.pdf",
        f"{uuid.uuid4()}/{'a' * 32}.exe",
        f"{uuid.uuid4()}/My Resume.pdf",
        "",
    ],
)
def test_malicious_or_foreign_keys_are_rejected(tmp_path: Path, key: str) -> None:
    storage = LocalFileStorage(tmp_path)

    with pytest.raises(StorageKeyError):
        validate_storage_key(key)
    with pytest.raises(StorageKeyError):
        storage.read(key)
    with pytest.raises(StorageKeyError):
        storage.save(key, b"x")


def test_save_read_delete_round_trip(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "private")
    key = new_storage_key(uuid.uuid4(), "docx")

    storage.save(key, b"content")

    assert storage.exists(key)
    assert storage.read(key) == b"content"
    assert (tmp_path / "private" / key).is_file()
    storage.delete(key)
    assert not storage.exists(key)
    storage.delete(key)  # deleting twice is fine
    with pytest.raises(StoredObjectNotFoundError):
        storage.read(key)


def test_existing_objects_are_never_overwritten(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = new_storage_key(uuid.uuid4(), "pdf")
    storage.save(key, b"first")

    with pytest.raises(StorageError):
        storage.save(key, b"second")
    assert storage.read(key) == b"first"


def test_default_storage_directory_is_outside_the_frontend() -> None:
    from app.core.config import BACKEND_DIR, Settings

    default = Settings.model_fields["resume_storage_dir"].default
    assert default.is_relative_to(BACKEND_DIR)
    assert "frontend" not in default.parts and "public" not in default.parts
