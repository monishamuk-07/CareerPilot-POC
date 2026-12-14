"""Result types shared by the text extractors."""

from dataclasses import dataclass, field
from enum import StrEnum


class ExtractionStatus(StrEnum):
    OK = "ok"
    EMPTY = "empty"  # no usable text and no images: nothing to read
    SCANNED = "scanned"  # pages are images without a text layer (OCR is not supported)


class TextExtractionError(Exception):
    """The document could not be parsed. The message never contains document text."""


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    """Raw text pulled from a document, before cleaning."""

    status: ExtractionStatus
    text: str
    page_count: int | None = None
    # External link targets (http, https, mailto) found in annotations or relationships.
    # Resumes often hide LinkedIn/GitHub URLs behind link text such as "LinkedIn".
    links: list[str] = field(default_factory=list)


# Fewer letters/digits than this means the document has no meaningful text layer.
MIN_MEANINGFUL_CHARS = 40


def meaningful_char_count(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def keep_link(uri: str | None) -> str | None:
    """Return a cleaned external link, or None for internal/unsafe targets."""
    if not uri:
        return None
    uri = uri.strip()
    if len(uri) > 500 or any(ch.isspace() for ch in uri):
        return None
    lowered = uri.lower()
    if lowered.startswith(("http://", "https://", "mailto:")):
        return uri
    return None
