"""Text embedding providers.

The default provider runs a Sentence Transformers model locally (no paid API).
The model is loaded once per process, on first use, and reused; batches of
texts are encoded together. Every vector returned is L2-normalised, so the
cosine similarity of two vectors is their dot product.

Failures are reported as ``EmbeddingError`` with a stable ``code`` and a flag
saying whether retrying later can help (a download that failed) or not (the
package is not installed, the model has the wrong size).
"""

import logging
import math
import os
import tempfile
import threading
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings, get_settings
from app.models.types import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)


class EmbeddingError(Exception):
    """An embedding could not be produced. ``message`` is safe to show to users."""

    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class EmbeddingProvider(Protocol):
    @property
    def model_name(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one L2-normalised vector per text, in order."""
        ...


# --------------------------------------------------------------------------- vector helpers
def normalize(vector: Sequence[float]) -> list[float]:
    """Scale to unit length. A zero or non-finite vector cannot be compared and is rejected."""
    values = [float(item) for item in vector]
    if not all(math.isfinite(item) for item in values):
        raise EmbeddingError("invalid_vector", "The embedding model returned invalid numbers.", retryable=False)
    norm = math.sqrt(sum(item * item for item in values))
    if norm == 0:
        raise EmbeddingError("invalid_vector", "The embedding model returned an empty vector.", retryable=False)
    return [item / norm for item in values]


def mean_pool(vectors: Sequence[Sequence[float]]) -> list[float]:
    """Average several chunk vectors into one document vector, then normalise it."""
    if not vectors:
        raise EmbeddingError("invalid_vector", "There was no text to embed.", retryable=False)
    size = len(vectors[0])
    totals = [0.0] * size
    for vector in vectors:
        if len(vector) != size:
            raise EmbeddingError("invalid_vector", "Chunk vectors have different sizes.", retryable=False)
        for index, value in enumerate(vector):
            totals[index] += value
    return normalize([value / len(vectors) for value in totals])


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    """Cosine similarity of two unit vectors, clamped to [-1, 1]."""
    if len(left) != len(right):
        raise ValueError("Vectors have different sizes")
    value = math.fsum(a * b for a, b in zip(left, right, strict=True))
    return max(-1.0, min(1.0, value))


# --------------------------------------------------------------------------- providers
class DisabledEmbeddingProvider:
    """Used when EMBEDDING_PROVIDER=disabled: every call fails with a clear message."""

    def __init__(self, model_name: str = "disabled") -> None:
        self._model_name = model_name

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return EMBEDDING_DIMENSIONS

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError(
            "embeddings_disabled",
            "Job matching is turned off on this server (EMBEDDING_PROVIDER=disabled).",
            retryable=False,
        )


class SentenceTransformerProvider:
    """Local Sentence Transformers model, loaded lazily and shared by all callers in the process."""

    def __init__(
        self,
        model_name: str,
        *,
        device: str = "cpu",
        batch_size: int = 32,
        cache_dir: Path | None = None,
        allow_download: bool = True,
        expected_dimensions: int = EMBEDDING_DIMENSIONS,
    ) -> None:
        self._model_name = model_name
        self._device = device
        self._batch_size = batch_size
        self._cache_dir = cache_dir
        self._allow_download = allow_download
        self._expected_dimensions = expected_dimensions
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return self._expected_dimensions

    def cache_directory(self) -> Path | None:
        """Where the model is cached: EMBEDDING_CACHE_DIR, else Hugging Face's own setting (HF_HUB_CACHE / HF_HOME)."""
        if self._cache_dir is not None:
            return self._cache_dir
        try:
            from huggingface_hub import constants
        except ImportError:
            return None
        return Path(constants.HF_HUB_CACHE)

    def download_cache_directory(self) -> Path | None:
        """Hugging Face's Xet download cache (HF_XET_CACHE, else HF_HOME/xet), used for large model files.

        It is read from the process environment by the downloader itself, so EMBEDDING_CACHE_DIR does not move it.
        """
        try:
            from huggingface_hub import constants
        except ImportError:
            return None
        if getattr(constants, "HF_HUB_DISABLE_XET", False) or not getattr(constants, "HF_XET_CACHE", None):
            return None
        return Path(constants.HF_XET_CACHE)

    def _check_cache_directory(self) -> None:
        """Fail fast, and without retries, when a cache folder is unusable (e.g. on a missing drive)."""
        model_cache = self.cache_directory()
        writable = [model_cache, self.download_cache_directory()] if self._allow_download else []
        directory: Path | None = None
        try:
            for directory in writable:
                if directory is not None:
                    directory.mkdir(parents=True, exist_ok=True)
                    with tempfile.TemporaryFile(dir=directory):
                        pass
            if not self._allow_download and model_cache is not None:
                directory = model_cache
                if not model_cache.is_dir() or not os.access(model_cache, os.R_OK):
                    raise FileNotFoundError(model_cache)
        except OSError:
            # The path stays in the server log; the stored, user-visible message names the settings only.
            logger.error("Embedding model cache folder is not usable: path=%s", directory)
            raise EmbeddingError(
                "embedding_cache_unavailable",
                "The embedding model cache folder is missing or not writable. "
                "Set HF_HOME (or EMBEDDING_CACHE_DIR and HF_XET_CACHE) to a writable folder.",
                retryable=False,
            ) from None

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError:
                raise EmbeddingError(
                    "embeddings_not_installed",
                    "The embedding library is not installed on the server (pip install -r requirements-ml.txt).",
                    retryable=False,
                ) from None
            self._check_cache_directory()
            try:
                model = SentenceTransformer(
                    self._model_name,
                    device=self._device,
                    cache_folder=str(self._cache_dir) if self._cache_dir else None,
                    local_files_only=not self._allow_download,
                )
            except Exception as exc:  # noqa: BLE001 - download, file, and device errors vary widely
                logger.error("Embedding model could not be loaded: model=%s error=%s", self._model_name, type(exc).__name__)
                raise EmbeddingError(
                    "embedding_model_unavailable",
                    "The embedding model could not be loaded. It may still need to be downloaded.",
                    retryable=self._allow_download,
                ) from None
            # Renamed in sentence-transformers 6; the old name still works but warns.
            get_dimension = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
            dimensions = get_dimension()
            if dimensions != self._expected_dimensions:
                raise EmbeddingError(
                    "embedding_dimension_mismatch",
                    f"The embedding model produces {dimensions}-dimensional vectors; "
                    f"the database stores {self._expected_dimensions}.",
                    retryable=False,
                )
            logger.info("Embedding model loaded: model=%s device=%s", self._model_name, self._device)
            self._model = model
            return model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load()
        try:
            raw = model.encode(
                list(texts),
                batch_size=self._batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:  # noqa: BLE001 - inference errors come from torch and vary
            logger.error("Embedding inference failed: model=%s error=%s", self._model_name, type(exc).__name__)
            raise EmbeddingError(
                "embedding_inference_failed", "The embedding model failed while processing text.", retryable=True
            ) from None
        vectors = [normalize(row.tolist()) for row in raw]
        if any(len(vector) != self._expected_dimensions for vector in vectors):
            raise EmbeddingError(
                "embedding_dimension_mismatch", "The embedding model returned vectors of an unexpected size.",
                retryable=False,
            )
        return vectors


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "disabled":
        return DisabledEmbeddingProvider()
    return SentenceTransformerProvider(
        settings.embedding_model,
        device=settings.embedding_device,
        batch_size=settings.embedding_batch_size,
        cache_dir=settings.embedding_cache_dir,
        allow_download=settings.embedding_allow_download,
    )


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    """The process-wide provider: the model is loaded at most once per process."""
    return build_embedding_provider(get_settings())
