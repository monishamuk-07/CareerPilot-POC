"""Processing failure codes, their user-facing messages, and whether retrying can help."""

PROCESSING_ERRORS: dict[str, tuple[str, bool]] = {
    # code: (message shown to the user, retryable)
    "scanned_document": (
        "This file looks scanned or image-only, so it has no selectable text. Text recognition "
        "(OCR) is not supported yet. Upload a PDF with selectable text or a Word (.docx) file.",
        False,
    ),
    "no_text": ("No readable text was found in this file.", False),
    "extraction_failed": ("The file could not be read. It may be damaged.", False),
    "file_missing": ("The uploaded file is no longer available. Please upload it again.", False),
    "storage_error": ("The uploaded file could not be read from storage.", True),
    "llm_not_configured": (
        "AI extraction is not configured on the server. Your file was saved and can be processed later.",
        True,
    ),
    "llm_timeout": ("The AI service took too long to respond.", True),
    "llm_unavailable": ("The AI service is unavailable or rejected the request.", True),
    "llm_invalid_output": ("The AI service returned an unusable result after several attempts.", True),
    "queue_unavailable": ("The background processing service is unavailable.", True),
    "processing_timeout": ("Processing took too long and was stopped.", True),
    "internal_error": ("Processing failed because of an unexpected error.", True),
}


def message_for(code: str) -> str:
    return PROCESSING_ERRORS.get(code, PROCESSING_ERRORS["internal_error"])[0]


def is_retryable(code: str | None) -> bool:
    if code is None:
        return False
    return PROCESSING_ERRORS.get(code, ("", True))[1]
