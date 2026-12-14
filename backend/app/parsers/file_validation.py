"""Validate uploaded resume files before anything is stored.

Checks, in order: size, extension, declared MIME type, magic bytes, then the
document structure itself (the file must open as the format it claims to be).
Uploaded files are only ever parsed as data; nothing is executed.
"""

import io
import unicodedata
import zipfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath, PureWindowsPath

import pymupdf

from app.parsers.pdf_support import quiet_mupdf

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# Declared types browsers send for each format. Generic types are accepted because
# some platforms label .docx files as octet-stream; the magic-byte and structure
# checks below decide what the file really is.
_GENERIC_MIME_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})
_ACCEPTED_MIME = {
    "pdf": frozenset({PDF_MIME, "application/x-pdf"}) | _GENERIC_MIME_TYPES,
    "docx": frozenset({DOCX_MIME, "application/zip", "application/x-zip-compressed"})
    | _GENERIC_MIME_TYPES,
}
CANONICAL_MIME = {"pdf": PDF_MIME, "docx": DOCX_MIME}

_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy .doc and password-protected Office files

# Zip-bomb guards for DOCX (a DOCX is a ZIP archive).
_DOCX_MAX_ENTRIES = 2_000
_DOCX_MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
_DOCX_MAX_COMPRESSION_RATIO = 200
_DOCX_MAIN_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)

FILENAME_MAX_LENGTH = 200


class UploadErrorCode(StrEnum):
    EMPTY_FILE = "empty_file"
    FILE_TOO_LARGE = "file_too_large"
    UNSUPPORTED_EXTENSION = "unsupported_extension"
    UNSUPPORTED_MIME_TYPE = "unsupported_mime_type"
    SIGNATURE_MISMATCH = "signature_mismatch"
    LEGACY_OR_ENCRYPTED_OFFICE = "legacy_or_encrypted_office"
    CORRUPTED_FILE = "corrupted_file"
    ENCRYPTED_PDF = "encrypted_pdf"
    TOO_MANY_PAGES = "too_many_pages"
    MACRO_ENABLED = "macro_enabled"


class UploadValidationError(Exception):
    """The upload is not an acceptable resume. ``message`` is safe to show users."""

    def __init__(self, code: UploadErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def is_size_error(self) -> bool:
        return self.code is UploadErrorCode.FILE_TOO_LARGE

    @property
    def is_type_error(self) -> bool:
        return self.code in {
            UploadErrorCode.UNSUPPORTED_EXTENSION,
            UploadErrorCode.UNSUPPORTED_MIME_TYPE,
            UploadErrorCode.SIGNATURE_MISMATCH,
            UploadErrorCode.LEGACY_OR_ENCRYPTED_OFFICE,
            UploadErrorCode.MACRO_ENABLED,
        }


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """A file that passed every check."""

    file_type: str  # "pdf" or "docx"
    mime_type: str  # canonical MIME type for the detected format
    display_filename: str  # sanitised original name, for display only
    size: int
    page_count: int | None  # PDFs only


def sanitize_display_filename(raw: str | None, file_type: str) -> str:
    """Return a safe display name. It is never used to build a path."""
    name = raw or ""
    # Keep only the final component, whichever separator the client used.
    name = PureWindowsPath(PurePosixPath(name).name).name
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = " ".join(name.split()).strip(" .")
    if len(name) > FILENAME_MAX_LENGTH:
        stem, dot, ext = name.rpartition(".")
        keep = FILENAME_MAX_LENGTH - len(ext) - 1
        name = f"{stem[:keep]}.{ext}" if dot and 0 < len(ext) <= 10 and keep > 0 else name[:FILENAME_MAX_LENGTH]
    return name or f"resume.{file_type}"


def _extension_of(filename: str | None) -> str:
    base = PureWindowsPath(PurePosixPath(filename or "").name).name
    _, dot, ext = base.rpartition(".")
    return ext.lower() if dot else ""


def validate_resume_upload(
    data: bytes,
    filename: str | None,
    content_type: str | None,
    *,
    max_bytes: int,
    max_pages: int,
) -> ValidatedUpload:
    """Validate an uploaded resume or raise ``UploadValidationError``."""
    size = len(data)
    if size == 0:
        raise UploadValidationError(UploadErrorCode.EMPTY_FILE, "The file is empty.")
    if size > max_bytes:
        raise UploadValidationError(
            UploadErrorCode.FILE_TOO_LARGE,
            f"The file is larger than the {max_bytes // (1024 * 1024) or 1} MB limit.",
        )

    extension = _extension_of(filename)
    if extension not in _ACCEPTED_MIME:
        raise UploadValidationError(
            UploadErrorCode.UNSUPPORTED_EXTENSION, "Only PDF (.pdf) and Word (.docx) files are supported."
        )

    declared = (content_type or "").split(";", 1)[0].strip().lower()
    if declared not in _ACCEPTED_MIME[extension]:
        raise UploadValidationError(
            UploadErrorCode.UNSUPPORTED_MIME_TYPE,
            "The file type does not match a PDF or Word (.docx) document.",
        )

    if extension == "pdf":
        page_count = _validate_pdf(data, max_pages)
    else:
        _validate_docx(data)
        page_count = None

    return ValidatedUpload(
        file_type=extension,
        mime_type=CANONICAL_MIME[extension],
        display_filename=sanitize_display_filename(filename, extension),
        size=size,
        page_count=page_count,
    )


def _validate_pdf(data: bytes, max_pages: int) -> int:
    if not data.startswith(_PDF_MAGIC):
        raise UploadValidationError(
            UploadErrorCode.SIGNATURE_MISMATCH, "The file content is not a valid PDF document."
        )
    try:
        with quiet_mupdf(), pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass or document.is_encrypted:
                raise UploadValidationError(
                    UploadErrorCode.ENCRYPTED_PDF,
                    "Password-protected PDFs are not supported. Remove the password and upload again.",
                )
            # MuPDF silently repairs damaged files. A repaired file that has also lost its
            # end-of-file marker was cut off (interrupted upload or copy), so content is missing.
            if document.is_repaired and b"%%EOF" not in data[-2048:]:
                raise UploadValidationError(
                    UploadErrorCode.CORRUPTED_FILE, "The PDF is incomplete or damaged."
                )
            page_count = document.page_count
            if page_count < 1:
                raise UploadValidationError(
                    UploadErrorCode.CORRUPTED_FILE, "The PDF has no pages or is damaged."
                )
            if page_count > max_pages:
                raise UploadValidationError(
                    UploadErrorCode.TOO_MANY_PAGES,
                    f"The PDF has {page_count} pages. Resumes can have at most {max_pages}.",
                )
            # Loading every page catches broken page trees that open() tolerates.
            for page in document:
                page.get_text("text")
            return page_count
    except UploadValidationError:
        raise
    except Exception:  # MuPDF raises several exception types for damaged files
        raise UploadValidationError(
            UploadErrorCode.CORRUPTED_FILE, "The PDF is damaged or could not be read."
        ) from None


def _validate_docx(data: bytes) -> None:
    if data.startswith(_OLE_MAGIC):
        raise UploadValidationError(
            UploadErrorCode.LEGACY_OR_ENCRYPTED_OFFICE,
            "This looks like a legacy .doc or password-protected Word file. "
            "Save it as an unprotected .docx and upload again.",
        )
    if not data.startswith(_ZIP_MAGIC):
        raise UploadValidationError(
            UploadErrorCode.SIGNATURE_MISMATCH, "The file content is not a valid Word (.docx) document."
        )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > _DOCX_MAX_ENTRIES:
                raise UploadValidationError(
                    UploadErrorCode.CORRUPTED_FILE, "The Word document has an unexpected structure."
                )
            total = 0
            for entry in entries:
                total += entry.file_size
                ratio = entry.file_size / max(entry.compress_size, 1)
                if total > _DOCX_MAX_UNCOMPRESSED_BYTES or (
                    entry.file_size > 1024 * 1024 and ratio > _DOCX_MAX_COMPRESSION_RATIO
                ):
                    raise UploadValidationError(
                        UploadErrorCode.CORRUPTED_FILE,
                        "The Word document expands to an unsafe size.",
                    )
            names = {entry.filename for entry in entries}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise UploadValidationError(
                    UploadErrorCode.SIGNATURE_MISMATCH,
                    "The file content is not a valid Word (.docx) document.",
                )
            content_types = archive.read("[Content_Types].xml").decode("utf-8", errors="replace")
            if "macroEnabled" in content_types or "word/vbaProject.bin" in names:
                raise UploadValidationError(
                    UploadErrorCode.MACRO_ENABLED,
                    "Macro-enabled Word documents are not accepted. Save the file as a plain .docx.",
                )
            if _DOCX_MAIN_CONTENT_TYPE not in content_types:
                raise UploadValidationError(
                    UploadErrorCode.SIGNATURE_MISMATCH,
                    "The file content is not a valid Word (.docx) document.",
                )
            if archive.testzip() is not None:
                raise UploadValidationError(
                    UploadErrorCode.CORRUPTED_FILE, "The Word document is damaged."
                )
    except UploadValidationError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, KeyError, ValueError, OSError, EOFError):
        raise UploadValidationError(
            UploadErrorCode.CORRUPTED_FILE, "The Word document is damaged or could not be read."
        ) from None

    # Finally, the document must load with the same library that extracts it.
    from app.parsers.docx_extractor import open_docx

    try:
        open_docx(data)
    except Exception:
        raise UploadValidationError(
            UploadErrorCode.CORRUPTED_FILE, "The Word document is damaged or could not be read."
        ) from None
