"""Text extraction from Word (.docx) files with python-docx.

The body is walked in document order (paragraphs, tables, content controls),
so section headings stay next to their content. Headers, footers, and text
boxes, which resumes often use for contact details, are included.
"""

import io
import logging
from collections.abc import Iterator

import docx
from docx.document import Document as DocxDocument
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from app.parsers.types import (
    MIN_MEANINGFUL_CHARS,
    ExtractedDocument,
    ExtractionStatus,
    TextExtractionError,
    keep_link,
    meaningful_char_count,
)

logger = logging.getLogger(__name__)

_P, _TBL, _SDT, _SDT_CONTENT = qn("w:p"), qn("w:tbl"), qn("w:sdt"), qn("w:sdtContent")
_TR, _TC, _TXBX, _NUMPR = qn("w:tr"), qn("w:tc"), qn("w:txbxContent"), qn("w:numPr")


def open_docx(data: bytes) -> DocxDocument:
    """Load a DOCX from bytes. Raises on damaged files."""
    return docx.Document(io.BytesIO(data))


def _is_heading(paragraph: Paragraph) -> bool:
    try:
        name = (paragraph.style.name or "") if paragraph.style is not None else ""
    except (KeyError, ValueError):
        return False
    return name.startswith(("Heading", "Title"))


def _is_list_item(paragraph: Paragraph) -> bool:
    ppr = paragraph._p.pPr
    if ppr is not None and ppr.find(_NUMPR) is not None:
        return True
    try:
        name = (paragraph.style.name or "") if paragraph.style is not None else ""
    except (KeyError, ValueError):
        return False
    return name.startswith("List")


def _textbox_texts(p_element: object, parent: object) -> Iterator[str]:
    """Yield text from text boxes anchored in a paragraph (deduplicated: Word stores
    a modern copy and a legacy VML fallback of the same box)."""
    seen: set[str] = set()
    for box in p_element.iter(_TXBX):  # type: ignore[attr-defined]
        lines = [Paragraph(p, parent).text.strip() for p in box.iterchildren(_P)]  # type: ignore[arg-type]
        text = "\n".join(line for line in lines if line)
        if text and text not in seen:
            seen.add(text)
            yield text


def _walk(container: object, parent: object) -> Iterator[str]:
    """Yield text blocks for the block-level children of a body, cell, or sdt."""
    for child in container.iterchildren():  # type: ignore[attr-defined]
        if child.tag == _P:
            paragraph = Paragraph(child, parent)  # type: ignore[arg-type]
            text = paragraph.text.strip()
            if text:
                if _is_heading(paragraph):
                    yield f"\n{text}"
                elif _is_list_item(paragraph):
                    yield f"- {text}"
                else:
                    yield text
            yield from _textbox_texts(child, parent)
        elif child.tag == _TBL:
            yield from _walk_table(child, parent)
        elif child.tag == _SDT:
            content = child.find(_SDT_CONTENT)
            if content is not None:
                yield from _walk(content, parent)


def _walk_table(table: object, parent: object) -> Iterator[str]:
    for row in table.iterchildren(_TR):  # type: ignore[attr-defined]
        cells: list[str] = []
        for cell in row.iterchildren(_TC):
            cell_text = "\n".join(_walk(cell, parent)).strip()
            if cell_text and cell_text not in cells:  # merged cells repeat their content
                cells.append(cell_text)
        if not cells:
            continue
        if all("\n" not in cell for cell in cells):
            yield " | ".join(cells)
        else:  # layout tables (two-column resumes): keep each column's content together
            for cell in cells:
                yield f"\n{cell}"


def _header_footer_texts(document: DocxDocument, kind: str) -> list[str]:
    texts: list[str] = []
    for section in document.sections:
        for attr in (f"first_page_{kind}", kind, f"even_page_{kind}"):
            part = getattr(section, attr)
            # Linked parts have no definition; touching them would create an empty one.
            if part.is_linked_to_previous:
                continue
            text = "\n".join(_walk(part._element, part)).strip()
            if text and text not in texts:
                texts.append(text)
    return texts


def _hyperlinks(document: DocxDocument) -> list[str]:
    links: list[str] = []
    for rel in document.part.rels.values():
        if rel.reltype == RT.HYPERLINK and rel.is_external:
            uri = keep_link(rel.target_ref)
            if uri and uri not in links:
                links.append(uri)
    return links


def _has_images(document: DocxDocument) -> bool:
    return any(rel.reltype == RT.IMAGE for rel in document.part.rels.values())


def extract_docx_text(data: bytes) -> ExtractedDocument:
    """Extract text in reading order, with headers first and footers last."""
    try:
        document = open_docx(data)
        blocks = _header_footer_texts(document, "header")
        blocks.extend(_walk(document.element.body, document))
        blocks.extend(_header_footer_texts(document, "footer"))
        links = _hyperlinks(document)
        has_images = _has_images(document)
    except Exception as exc:  # python-docx/lxml raise many types for damaged files
        logger.warning("DOCX text extraction failed: %s", type(exc).__name__)
        raise TextExtractionError("DOCX could not be parsed") from None

    text = "\n".join(blocks).strip()
    if meaningful_char_count(text) < MIN_MEANINGFUL_CHARS:
        status = ExtractionStatus.SCANNED if has_images else ExtractionStatus.EMPTY
        return ExtractedDocument(status=status, text="", links=links)
    return ExtractedDocument(status=ExtractionStatus.OK, text=text, links=links)
