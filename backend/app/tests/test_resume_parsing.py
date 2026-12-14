"""Unit tests for upload validation, text extraction, text cleaning, and contact detection.

No database and no LLM: real PDF/DOCX files are generated in memory.
"""

import pytest

from app.parsers.contact_details import (
    EMAIL_PLACEHOLDER,
    LINK_PLACEHOLDER,
    PHONE_PLACEHOLDER,
    find_contact_details,
    redact_contact_details,
)
from app.parsers.docx_extractor import extract_docx_text
from app.parsers.file_validation import (
    DOCX_MIME,
    PDF_MIME,
    UploadErrorCode,
    UploadValidationError,
    sanitize_display_filename,
    validate_resume_upload,
)
from app.parsers.pdf_extractor import extract_pdf_text
from app.parsers.text_cleaning import clean_text, remove_repeated_page_lines
from app.parsers.types import ExtractionStatus, TextExtractionError
from app.tests.resume_factories import (
    SAMPLE_RESUME_LINES,
    make_blank_pdf,
    make_docx,
    make_empty_docx,
    make_encrypted_pdf,
    make_image_only_docx,
    make_image_pdf,
    make_macro_docx,
    make_text_pdf,
    make_zip_without_word_document,
)

MAX = 5 * 1024 * 1024


def _validate(data: bytes, filename: str, content_type: str = "", *, max_bytes: int = MAX, max_pages: int = 20):  # type: ignore[no-untyped-def]
    return validate_resume_upload(data, filename, content_type, max_bytes=max_bytes, max_pages=max_pages)


def _rejected(data: bytes, filename: str, content_type: str = "", **kwargs: int) -> UploadErrorCode:
    with pytest.raises(UploadValidationError) as caught:
        _validate(data, filename, content_type, **kwargs)
    return caught.value.code


# ------------------------------------------------------------------ upload validation
def test_valid_pdf_is_accepted() -> None:
    result = _validate(make_text_pdf(), "Ada CV.pdf", PDF_MIME)

    assert result.file_type == "pdf"
    assert result.mime_type == PDF_MIME
    assert result.page_count == 1
    assert result.display_filename == "Ada CV.pdf"


def test_valid_docx_is_accepted() -> None:
    result = _validate(make_docx(), "cv.DOCX", DOCX_MIME)

    assert result.file_type == "docx"
    assert result.page_count is None


def test_docx_labelled_octet_stream_is_accepted_after_content_checks() -> None:
    assert _validate(make_docx(), "cv.docx", "application/octet-stream").file_type == "docx"


@pytest.mark.parametrize("filename", ["resume.txt", "resume.exe", "resume.doc", "resume", "resume.pdf.exe", "resume.html"])
def test_unsupported_extensions_are_rejected(filename: str) -> None:
    assert _rejected(make_text_pdf(), filename) is UploadErrorCode.UNSUPPORTED_EXTENSION


def test_declared_mime_type_must_match_extension() -> None:
    assert _rejected(make_text_pdf(), "cv.pdf", "image/png") is UploadErrorCode.UNSUPPORTED_MIME_TYPE
    assert _rejected(make_docx(), "cv.docx", PDF_MIME) is UploadErrorCode.UNSUPPORTED_MIME_TYPE


def test_pdf_extension_with_other_content_is_rejected_by_signature() -> None:
    assert _rejected(make_docx(), "cv.pdf", PDF_MIME) is UploadErrorCode.SIGNATURE_MISMATCH
    assert _rejected(b"<html><script>alert(1)</script></html>", "cv.pdf") is UploadErrorCode.SIGNATURE_MISMATCH


def test_docx_extension_with_other_content_is_rejected_by_signature() -> None:
    assert _rejected(make_text_pdf(), "cv.docx") is UploadErrorCode.SIGNATURE_MISMATCH
    assert _rejected(make_zip_without_word_document(), "cv.docx") is UploadErrorCode.SIGNATURE_MISMATCH


def test_empty_file_is_rejected() -> None:
    assert _rejected(b"", "cv.pdf", PDF_MIME) is UploadErrorCode.EMPTY_FILE


def test_oversized_file_is_rejected() -> None:
    data = make_text_pdf()
    assert _rejected(data, "cv.pdf", max_bytes=len(data) - 1) is UploadErrorCode.FILE_TOO_LARGE


def test_malformed_pdf_is_rejected() -> None:
    assert _rejected(b"%PDF-1.7\nthis is not a real pdf body\n%%EOF", "cv.pdf") is UploadErrorCode.CORRUPTED_FILE


def test_truncated_pdf_is_rejected() -> None:
    data = make_text_pdf()
    assert _rejected(data[: len(data) // 3], "cv.pdf") is UploadErrorCode.CORRUPTED_FILE


def test_malformed_docx_is_rejected() -> None:
    assert _rejected(b"PK\x03\x04" + b"\x00garbage" * 50, "cv.docx") is UploadErrorCode.CORRUPTED_FILE


def test_truncated_docx_is_rejected() -> None:
    data = make_docx()
    assert _rejected(data[: len(data) // 2], "cv.docx") is UploadErrorCode.CORRUPTED_FILE


def test_encrypted_pdf_is_rejected() -> None:
    assert _rejected(make_encrypted_pdf(), "cv.pdf") is UploadErrorCode.ENCRYPTED_PDF


def test_legacy_doc_or_encrypted_office_file_is_rejected() -> None:
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600
    assert _rejected(ole, "cv.docx") is UploadErrorCode.LEGACY_OR_ENCRYPTED_OFFICE


def test_macro_enabled_document_is_rejected() -> None:
    assert _rejected(make_macro_docx(), "cv.docx") is UploadErrorCode.MACRO_ENABLED


def test_pdf_with_too_many_pages_is_rejected() -> None:
    data = make_text_pdf(pages=3)
    assert _rejected(data, "cv.pdf", max_pages=2) is UploadErrorCode.TOO_MANY_PAGES


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\ada\\My CV.pdf", "My CV.pdf"),
        ("/var/www/../cv.docx", "cv.docx"),
        ("cv\x00\x1f.pdf", "cv.pdf"),
        ("   ", "resume.pdf"),
        (None, "resume.pdf"),
        ("..", "resume.pdf"),
    ],
)
def test_display_filename_never_keeps_paths_or_control_characters(raw: str | None, expected: str) -> None:
    assert sanitize_display_filename(raw, "pdf") == expected


def test_display_filename_is_length_limited_and_keeps_extension() -> None:
    name = sanitize_display_filename("x" * 500 + ".pdf", "pdf")
    assert len(name) <= 200
    assert name.endswith(".pdf")


# ------------------------------------------------------------------ PDF extraction
def test_pdf_text_extraction_keeps_sections_and_links() -> None:
    result = extract_pdf_text(make_text_pdf(links=["https://adalovelace.dev"]), max_pages=20)

    assert result.status is ExtractionStatus.OK
    assert result.page_count == 1
    assert "Analytical Engines Ltd - Senior Software Engineer" in result.text
    assert result.text.index("EXPERIENCE") < result.text.index("EDUCATION")
    assert result.links == ["https://adalovelace.dev"]


def test_scanned_image_only_pdf_is_detected_not_ocrd() -> None:
    result = extract_pdf_text(make_image_pdf(pages=2), max_pages=20)

    assert result.status is ExtractionStatus.SCANNED
    assert result.text == ""


def test_scanned_pdf_with_a_tiny_typed_caption_is_still_scanned() -> None:
    result = extract_pdf_text(make_image_pdf(pages=2, caption="Page footer"), max_pages=20)
    assert result.status is ExtractionStatus.SCANNED


def test_blank_pdf_has_no_text() -> None:
    result = extract_pdf_text(make_blank_pdf(), max_pages=20)
    assert result.status is ExtractionStatus.EMPTY


def test_pdf_extraction_of_garbage_raises_safe_error() -> None:
    with pytest.raises(TextExtractionError) as caught:
        extract_pdf_text(b"%PDF-1.4 nonsense", max_pages=20)
    assert "nonsense" not in str(caught.value)


def test_pdf_running_headers_are_kept_once() -> None:
    pages = [
        ["Ada Lovelace - Resume", "Experience at company one in Python.", "Page 1 of 2"],
        ["Ada Lovelace - Resume", "Education at a university in London.", "Page 2 of 2"],
    ]
    result = extract_pdf_text(make_text_pdf(page_lines=pages), max_pages=20)
    cleaned = clean_text(result.text)

    assert cleaned.count("Ada Lovelace - Resume") == 1
    assert "Page 1 of 2" not in cleaned
    assert "Education at a university" in cleaned


# ------------------------------------------------------------------ DOCX extraction
def test_docx_extraction_reads_header_body_table_bullets_and_hyperlinks() -> None:
    result = extract_docx_text(make_docx())

    assert result.status is ExtractionStatus.OK
    text = result.text
    assert text.startswith("Ada Lovelace | ada@example.com")  # header comes first
    assert "Languages | Python, TypeScript, SQL" in text  # table row kept together
    assert "- Led migration of the billing service" in text  # list-style paragraph
    assert "\nExperience" in text  # heading starts a new block
    assert result.links == ["https://www.linkedin.com/in/ada-lovelace"]


def test_image_only_docx_is_reported_as_scanned() -> None:
    assert extract_docx_text(make_image_only_docx()).status is ExtractionStatus.SCANNED


def test_empty_docx_has_no_text() -> None:
    assert extract_docx_text(make_empty_docx()).status is ExtractionStatus.EMPTY


def test_docx_extraction_of_garbage_raises_safe_error() -> None:
    with pytest.raises(TextExtractionError):
        extract_docx_text(b"PK\x03\x04 not a zip")


# ------------------------------------------------------------------ text cleaning
def test_clean_text_normalises_whitespace_bullets_and_artifacts() -> None:
    raw = (
        "Ada\u00a0\u00a0Lovelace\t\n"
        "\ufb01nance team\u200b lead\n"  # ligature and zero-width space
        "\uf0b7 Built APIs\n"  # Symbol-font private-use bullet
        "\u25cf   Led a team\n"
        "______________\n"  # separator line
        "Python ............ Expert\n"  # dot leaders
        "\n\n\n\n"
        "Page 2 of 3\n"
        "Contact\x07 me\r\n"
    )

    assert clean_text(raw) == (
        "Ada Lovelace\nfinance team lead\n- Built APIs\n- Led a team\nPython Expert\n\nContact me"
    )


def test_clean_text_keeps_meaningful_hyphens_and_numbers() -> None:
    assert clean_text("2019 - 2021\nC++ / C#\n-5% cost") == "2019 - 2021\nC++ / C#\n-5% cost"


def test_clean_text_truncates_at_a_line_boundary() -> None:
    text = "\n".join(f"line number {i}" for i in range(100))
    cleaned = clean_text(text, max_chars=200)
    assert len(cleaned) <= 200
    assert cleaned.endswith(tuple("0123456789"))


def test_remove_repeated_page_lines_needs_every_page() -> None:
    pages = ["Header\nOne", "Header\nTwo", "Other\nThree"]
    assert remove_repeated_page_lines(pages) == pages


# ------------------------------------------------------------------ contact details
def test_contact_details_are_found_deterministically() -> None:
    text = "\n".join(SAMPLE_RESUME_LINES)
    details = find_contact_details(text, ["https://adalovelace.github.io/"])

    assert details.email == "ada@example.com"
    assert details.phone == "+44 20 7946 0958"
    assert details.linkedin_url == "https://linkedin.com/in/ada-lovelace"
    assert details.github_url == "https://github.com/adalovelace"
    assert details.portfolio_url == "https://adalovelace.github.io/"


def test_date_ranges_are_not_mistaken_for_phone_numbers() -> None:
    details = find_contact_details("Experience 2019 - 2021 2022 - 2024\nGrade 2018-2019")
    assert details.phone is None


def test_mailto_links_provide_an_email_when_text_has_none() -> None:
    details = find_contact_details("Ada Lovelace\nEmail me", ["mailto:ada@example.com?subject=Hi"])
    assert details.email == "ada@example.com"


def test_redaction_removes_contact_details_before_llm() -> None:
    text = "\n".join(SAMPLE_RESUME_LINES)
    redacted = redact_contact_details(text)

    assert "ada@example.com" not in redacted
    assert "7946" not in redacted
    assert "linkedin.com" not in redacted
    assert "github.com" not in redacted
    assert EMAIL_PLACEHOLDER in redacted and PHONE_PLACEHOLDER in redacted and LINK_PLACEHOLDER in redacted
    assert "Analytical Engines Ltd" in redacted  # content is untouched
    assert "Jan 2021 - Present" in redacted
