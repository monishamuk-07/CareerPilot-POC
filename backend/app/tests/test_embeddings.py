"""Embedding providers and the text that is embedded. No real model is loaded."""

import math
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from app.core.config import get_settings
from app.rag.documents import chunk_text, fingerprint, profile_chunks
from app.rag.embeddings import (
    DisabledEmbeddingProvider,
    EmbeddingError,
    SentenceTransformerProvider,
    build_embedding_provider,
    cosine,
    mean_pool,
    normalize,
)
from app.tests.match_factories import profile_read


# --------------------------------------------------------------------------- vector helpers
def test_normalize_gives_unit_length_and_rejects_empty_or_invalid_vectors() -> None:
    vector = normalize([3.0, 4.0])
    assert vector == [0.6, 0.8]
    with pytest.raises(EmbeddingError) as zero:
        normalize([0.0, 0.0])
    assert zero.value.code == "invalid_vector" and not zero.value.retryable
    with pytest.raises(EmbeddingError):
        normalize([1.0, math.nan])


def test_mean_pool_averages_chunks_and_renormalises() -> None:
    pooled = mean_pool([[1.0, 0.0], [0.0, 1.0]])
    assert pooled == pytest.approx([math.sqrt(0.5), math.sqrt(0.5)])
    assert math.isclose(sum(value * value for value in pooled), 1.0)


def test_cosine_of_unit_vectors() -> None:
    assert cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine([1.0, 0.0], [-1.0, 0.0]) == -1.0
    with pytest.raises(ValueError):
        cosine([1.0], [1.0, 0.0])


# --------------------------------------------------------------------------- providers
class _FakeModel:
    """Stands in for sentence_transformers.SentenceTransformer."""

    instances = 0

    def __init__(self, name: str, **kwargs: Any) -> None:
        type(self).instances += 1
        self.kwargs = kwargs
        self.batches: list[tuple[list[str], int]] = []

    def get_embedding_dimension(self) -> int:
        return 384

    def encode(self, texts: list[str], batch_size: int, **kwargs: Any) -> Any:
        import numpy

        assert kwargs["normalize_embeddings"] is True
        self.batches.append((texts, batch_size))
        return numpy.array([[float(len(text))] + [1.0] * 383 for text in texts])


@pytest.fixture(autouse=True)
def _isolated_hf_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point Hugging Face's default cache at a temporary folder, whatever HF_HOME says on this machine."""
    from huggingface_hub import constants

    cache = tmp_path / "hf-hub"
    cache.mkdir()
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    monkeypatch.setattr(constants, "HF_XET_CACHE", str(tmp_path / "hf-xet"))
    monkeypatch.setattr(constants, "HF_HUB_DISABLE_XET", False)
    return cache


def _install_fake_library(monkeypatch: pytest.MonkeyPatch, model_class: type) -> None:
    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = model_class  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)


def test_disabled_provider_fails_with_a_clear_non_retryable_error() -> None:
    with pytest.raises(EmbeddingError) as error:
        DisabledEmbeddingProvider().embed(["text"])
    assert error.value.code == "embeddings_disabled"
    assert not error.value.retryable
    assert isinstance(build_embedding_provider(get_settings()), DisabledEmbeddingProvider)  # tests run disabled


def test_missing_library_is_reported_and_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # makes the import fail
    with pytest.raises(EmbeddingError) as error:
        SentenceTransformerProvider("any/model").embed(["text"])
    assert error.value.code == "embeddings_not_installed"
    assert not error.value.retryable


def test_model_download_failure_is_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    class Unreachable:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("We couldn't connect to huggingface.co")

    _install_fake_library(monkeypatch, Unreachable)
    with pytest.raises(EmbeddingError) as error:
        SentenceTransformerProvider("any/model").embed(["text"])
    assert error.value.code == "embedding_model_unavailable"
    assert error.value.retryable
    assert "huggingface" not in error.value.message  # the raw library error is not shown to users

    # Without downloads allowed, a missing model will not appear by retrying.
    with pytest.raises(EmbeddingError) as offline:
        SentenceTransformerProvider("any/model", allow_download=False).embed(["text"])
    assert not offline.value.retryable


def test_unusable_cache_folder_fails_fast_without_retries(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    loaded: list[str] = []

    class Tracking(_FakeModel):
        def __init__(self, name: str, **kwargs: Any) -> None:
            loaded.append(name)
            super().__init__(name, **kwargs)

    _install_fake_library(monkeypatch, Tracking)
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")  # a file where the cache folder should be: mkdir fails like a missing drive

    for allow_download in (True, False):
        provider = SentenceTransformerProvider("any/model", cache_dir=blocker / "hub", allow_download=allow_download)
        with pytest.raises(EmbeddingError) as error:
            provider.embed(["text"])
        assert error.value.code == "embedding_cache_unavailable"
        assert not error.value.retryable
        assert "EMBEDDING_CACHE_DIR" in error.value.message and str(tmp_path) not in error.value.message
    assert loaded == []  # the model is never constructed, so nothing is downloaded


def test_unusable_download_cache_is_caught_even_with_a_valid_model_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Large files are fetched through Xet, which caches under HF_HOME/xet whatever EMBEDDING_CACHE_DIR says."""
    from huggingface_hub import constants

    _install_fake_library(monkeypatch, _FakeModel)
    blocker = tmp_path / "missing-drive"
    blocker.write_text("x")
    monkeypatch.setattr(constants, "HF_XET_CACHE", str(blocker / "xet"))
    model_folder = tmp_path / "models"

    with pytest.raises(EmbeddingError) as error:
        SentenceTransformerProvider("any/model", cache_dir=model_folder).embed(["text"])
    assert error.value.code == "embedding_cache_unavailable" and not error.value.retryable
    assert "HF_HOME" in error.value.message

    # Offline, or with Xet turned off, nothing is downloaded through it, so it is not checked.
    model_folder.mkdir(exist_ok=True)
    assert len(SentenceTransformerProvider("any/model", cache_dir=model_folder, allow_download=False).embed(["a"])) == 1
    monkeypatch.setattr(constants, "HF_HUB_DISABLE_XET", True)
    assert len(SentenceTransformerProvider("any/model", cache_dir=model_folder).embed(["a"])) == 1


def test_cache_folder_comes_from_settings_or_hugging_face(_isolated_hf_cache: Path, tmp_path: Path) -> None:
    assert SentenceTransformerProvider("any/model").cache_directory() == _isolated_hf_cache
    explicit = tmp_path / "models"
    assert SentenceTransformerProvider("any/model", cache_dir=explicit).cache_directory() == explicit


def test_missing_cache_folder_is_created_when_downloads_are_allowed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _install_fake_library(monkeypatch, _FakeModel)
    cache = tmp_path / "new" / "hub"
    provider = SentenceTransformerProvider("any/model", cache_dir=cache)
    provider.embed(["text"])
    assert cache.is_dir()
    assert provider._model.kwargs["cache_folder"] == str(cache)  # noqa: SLF001

    # Offline mode never creates the folder: an empty, missing cache cannot hold the model.
    offline = SentenceTransformerProvider("any/model", cache_dir=tmp_path / "absent", allow_download=False)
    with pytest.raises(EmbeddingError) as error:
        offline.embed(["text"])
    assert error.value.code == "embedding_cache_unavailable"
    assert not (tmp_path / "absent").exists()


def test_wrong_dimension_model_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class Wide(_FakeModel):
        def get_embedding_dimension(self) -> int:
            return 768

    _install_fake_library(monkeypatch, Wide)
    with pytest.raises(EmbeddingError) as error:
        SentenceTransformerProvider("any/model").embed(["text"])
    assert error.value.code == "embedding_dimension_mismatch"
    assert not error.value.retryable


def test_inference_failure_is_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken(_FakeModel):
        def encode(self, texts: list[str], batch_size: int, **kwargs: Any) -> Any:
            raise RuntimeError("CUDA out of memory")

    _install_fake_library(monkeypatch, Broken)
    with pytest.raises(EmbeddingError) as error:
        SentenceTransformerProvider("any/model").embed(["text"])
    assert error.value.code == "embedding_inference_failed"
    assert error.value.retryable


def test_model_is_loaded_once_and_texts_are_batched_and_normalised(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeModel.instances = 0
    _install_fake_library(monkeypatch, _FakeModel)
    provider = SentenceTransformerProvider("any/model", batch_size=16, allow_download=False)

    first = provider.embed(["a", "bb", "ccc"])
    provider.embed(["dddd"])

    assert _FakeModel.instances == 1
    assert provider._model.kwargs["local_files_only"] is True  # noqa: SLF001
    assert provider._model.batches == [(["a", "bb", "ccc"], 16), (["dddd"], 16)]  # noqa: SLF001
    assert len(first) == 3 and all(len(vector) == 384 for vector in first)
    assert all(math.isclose(sum(value * value for value in vector), 1.0) for vector in first)
    assert provider.embed([]) == []


# --------------------------------------------------------------------------- embedded text
def test_profile_text_leaves_out_contact_details_and_names() -> None:
    profile = profile_read(
        skills={"programming_languages": ["Python"]},
        summary="Backend developer. Reach me at ada@example.com or +44 20 7946 0958, https://ada.example.dev",
        work_experience=[{"company": "Example Payments Ltd", "job_title": "Backend Engineer", "technologies": ["Python"]}],
    )
    profile.personal.full_name.value = "Ada Lovelace"
    profile.personal.email.value = "ada@example.com"
    profile.personal.location.value = "12 Example Street, London"

    text = " ".join(profile_chunks(profile))

    assert "Backend developer" in text and "Python" in text and "Backend Engineer" in text
    for private in ("ada@example.com", "7946", "ada.example.dev", "Ada Lovelace", "Example Street", "Example Payments"):
        assert private not in text
    assert "[EMAIL]" in text and "[PHONE]" in text and "[LINK]" in text


def test_chunking_keeps_order_and_limits_size() -> None:
    sections = ["one " * 100, "two " * 100, "three " * 100]
    chunks = chunk_text(sections, max_chunks=10, chunk_words=150)
    assert [len(chunk.split()) for chunk in chunks] == [150, 150]
    assert chunks[0].startswith("one") and chunks[1].endswith("three")
    assert len(chunk_text(["word " * 5000], max_chunks=3, chunk_words=150)) == 3


def test_fingerprint_changes_with_text_model_or_inputs() -> None:
    base = fingerprint("model-a", ["text"], {"x": 1})
    assert base == fingerprint("model-a", ["text"], {"x": 1})
    assert base != fingerprint("model-b", ["text"], {"x": 1})
    assert base != fingerprint("model-a", ["text!"], {"x": 1})
    assert base != fingerprint("model-a", ["text"], {"x": 2})
