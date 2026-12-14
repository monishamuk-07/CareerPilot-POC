"""Text extraction from PDF files with PyMuPDF."""

import logging

import pymupdf

from app.parsers.pdf_support import quiet_mupdf
from app.parsers.text_cleaning import remove_repeated_page_lines
from app.parsers.types import (
    MIN_MEANINGFUL_CHARS,
    ExtractedDocument,
    ExtractionStatus,
    TextExtractionError,
    keep_link,
    meaningful_char_count,
)

logger = logging.getLogger(__name__)

# A page with fewer letters/digits than this, but with images, looks scanned.
_SCANNED_PAGE_CHARS = 25


def extract_pdf_text(data: bytes, max_pages: int) -> ExtractedDocument:
    """Extract text page by page, keeping layout blocks apart with blank lines.

    Image-only PDFs are detected and reported as ``SCANNED``; no OCR is attempted
    and no text is invented for them.
    """
    try:
        with quiet_mupdf(), pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise TextExtractionError("PDF is encrypted")
            page_count = document.page_count
            pages: list[str] = []
            links: list[str] = []
            pages_with_images = 0
            image_only_pages = 0
            for index, page in enumerate(document):
                if index >= max_pages:
                    break
                # "blocks" groups text the way it is laid out; sort=True orders blocks
                # top-to-bottom, left-to-right, which keeps resume sections together.
                blocks = page.get_text("blocks", sort=True)
                texts = [block[4].strip() for block in blocks if block[6] == 0 and block[4].strip()]
                page_text = "\n\n".join(texts)
                pages.append(page_text)

                has_images = bool(page.get_images(full=False))
                if has_images:
                    pages_with_images += 1
                    if meaningful_char_count(page_text) < _SCANNED_PAGE_CHARS:
                        image_only_pages += 1

                for link in page.get_links():
                    uri = keep_link(link.get("uri"))
                    if uri and uri not in links:
                        links.append(uri)
    except TextExtractionError:
        raise
    except Exception as exc:  # damaged files raise a variety of MuPDF errors
        logger.warning("PDF text extraction failed: %s", type(exc).__name__)
        raise TextExtractionError("PDF could not be parsed") from None

    pages = remove_repeated_page_lines(pages)
    text = "\n\n".join(page for page in pages if page)
    total_chars = meaningful_char_count(text)
    processed = len(pages)

    if total_chars < MIN_MEANINGFUL_CHARS:
        status = ExtractionStatus.SCANNED if pages_with_images else ExtractionStatus.EMPTY
        return ExtractedDocument(status=status, text="", page_count=page_count, links=links)
    # Mostly image pages with a sliver of text (e.g. a scanned resume with a typed
    # footer) cannot be read reliably either.
    if processed and image_only_pages / processed > 0.5 and total_chars < processed * 200:
        return ExtractedDocument(
            status=ExtractionStatus.SCANNED, text="", page_count=page_count, links=links
        )
    return ExtractedDocument(
        status=ExtractionStatus.OK, text=text, page_count=page_count, links=links
    )
