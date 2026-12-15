"""Export a draft as plain text, Word (.docx) or PDF. The text is the user's edited version when there is one.

Content is user- and model-written text: it is escaped for the PDF's HTML layout and
added as plain runs to the Word document, so it cannot inject markup.
"""

import io
from html import escape

import pymupdf
from docx import Document

PDF_CSS = "body { font-family: serif; font-size: 11pt; color: #111827; } p { margin: 0 0 8pt 0; }"


def _paragraphs(text: str) -> list[str]:
    return [block.strip("\n") for block in text.replace("\r\n", "\n").split("\n\n") if block.strip()]


def to_txt(text: str) -> bytes:
    return (text.rstrip() + "\n").encode("utf-8")


def to_docx(text: str) -> bytes:
    document = Document()
    for block in _paragraphs(text):
        paragraph = document.add_paragraph()
        lines = block.split("\n")
        for index, line in enumerate(lines):
            run = paragraph.add_run(line)
            if index < len(lines) - 1:
                run.add_break()
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def to_pdf(text: str) -> bytes:
    html = "".join(f"<p>{escape(block).replace(chr(10), '<br/>')}</p>" for block in _paragraphs(text))
    story = pymupdf.Story(html=html, user_css=PDF_CSS)
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    page = pymupdf.paper_rect("a4")
    area = page + (56, 56, -56, -56)
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(area)
        story.draw(device)
        writer.end_page()
    writer.close()
    return buffer.getvalue()


MEDIA_TYPES = {
    "txt": "text/plain; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}
EXPORTERS = {"txt": to_txt, "docx": to_docx, "pdf": to_pdf}
