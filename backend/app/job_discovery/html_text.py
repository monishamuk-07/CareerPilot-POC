"""Turn job description HTML (or pasted text) into clean, structured plain text.

Descriptions are stored and shown as plain text only, so markup from providers
can never run in the browser. The converter keeps the structure that matters
for reading and for attribute extraction: headings, paragraphs, and bullets.

* ``<script>``, ``<style>``, ``<iframe>`` and similar elements are dropped with
  their contents.
* Entity-escaped HTML (Greenhouse returns ``&lt;p&gt;``) is unescaped first.
* Output is bounded in size.
"""

import html
import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal

BlockKind = Literal["heading", "paragraph", "bullet"]

MAX_DESCRIPTION_CHARS = 50_000
_MAX_HEADING_CHARS = 90

_DROP_WITH_CONTENT = frozenset(
    {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "head", "title",
     "form", "button", "select", "textarea"}
)
_BLOCK_TAGS = frozenset(
    {"p", "div", "section", "article", "header", "footer", "blockquote", "pre", "table", "tr", "ul", "ol",
     "dl", "dt", "dd", "main", "aside", "figure", "figcaption", "address", "center"}
)
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_EMPHASIS_TAGS = frozenset({"strong", "b"})
_ZERO_WIDTH = re.compile("[​‌‍⁠﻿­]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t  -   　]+")
_BULLET_PREFIX = re.compile(r"^\s*(?:[-*•·▪◦●○■□➢➤►▸‣⁃]|\(?\d{1,2}[.)]|\(?[a-z][.)](?=\s))\s+")
_HEADING_WORDS = re.compile(
    r"^(?:about|responsibilit|requirement|qualification|what you|what we|who you|your role|the role|"
    r"key|skills|benefits|perks|nice to have|preferred|bonus|desired|must have|minimum|basic|"
    r"day to day|duties|you will|you'll|we offer|why|our|job description|overview|summary)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TextBlock:
    kind: BlockKind
    text: str


def _clean_inline(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = _ZERO_WIDTH.sub("", value)
    value = _CONTROL.sub(" ", value)
    return _SPACES.sub(" ", value).strip()


def looks_entity_escaped(value: str) -> bool:
    """True for HTML that arrived entity-escaped, e.g. ``&lt;p&gt;Hello&lt;/p&gt;``."""
    return "&lt;" in value and value.count("<") < value.count("&lt;")


class _Converter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[TextBlock] = []
        self._buffer: list[str] = []
        self._kind: BlockKind = "paragraph"
        self._drop_depth = 0
        self._list_depth = 0
        # Tracks whether the current paragraph's text is all inside <strong>/<b>.
        self._emphasis_depth = 0
        self._plain_chars = 0
        self._emphasis_chars = 0

    # -- block management
    def _flush(self) -> None:
        text = _clean_inline("".join(self._buffer))
        kind = self._kind
        if text:
            if (
                kind == "paragraph"
                and self._emphasis_chars > 0
                and self._plain_chars == 0
                and len(text) <= _MAX_HEADING_CHARS
            ):
                kind = "heading"
            self.blocks.append(TextBlock(kind, text))
        self._buffer = []
        self._kind = "paragraph"
        self._plain_chars = 0
        self._emphasis_chars = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DROP_WITH_CONTENT:
            self._drop_depth += 1
            return
        if self._drop_depth:
            return
        if tag in _HEADING_TAGS:
            self._flush()
            self._kind = "heading"
        elif tag == "li":
            self._flush()
            self._kind = "bullet"
        elif tag in {"ul", "ol"}:
            self._flush()
            self._list_depth += 1
        elif tag in _BLOCK_TAGS:
            self._flush()
        elif tag == "br":
            if self._kind == "bullet":
                self._buffer.append(" ")
            else:
                self._flush()
        elif tag in _EMPHASIS_TAGS:
            self._emphasis_depth += 1
        elif tag in {"td", "th"}:
            self._buffer.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br" and not self._drop_depth:
            if self._kind == "bullet":
                self._buffer.append(" ")
            else:
                self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROP_WITH_CONTENT:
            self._drop_depth = max(0, self._drop_depth - 1)
            return
        if self._drop_depth:
            return
        if tag in _HEADING_TAGS or tag == "li" or tag in _BLOCK_TAGS:
            self._flush()
            if tag in {"ul", "ol"}:
                self._list_depth = max(0, self._list_depth - 1)
        elif tag in _EMPHASIS_TAGS:
            self._emphasis_depth = max(0, self._emphasis_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._drop_depth:
            return
        self._buffer.append(data)
        visible = len(data.strip())
        if self._emphasis_depth:
            self._emphasis_chars += visible
        else:
            self._plain_chars += visible

    def close(self) -> None:
        super().close()
        self._flush()


def _classify_text_line(line: str) -> TextBlock | None:
    text = _clean_inline(line)
    if not text:
        return None
    match = _BULLET_PREFIX.match(text)
    if match:
        rest = text[match.end():].strip()
        return TextBlock("bullet", rest) if rest else None
    if len(text) <= _MAX_HEADING_CHARS and (
        (text.endswith(":") and len(text.split()) <= 10)
        or (_HEADING_WORDS.match(text) and len(text.split()) <= 6 and not text.endswith((".", "!", "?")))
        or (text.isupper() and 1 <= len(text.split()) <= 8)
    ):
        return TextBlock("heading", text.rstrip(":").strip())
    return TextBlock("paragraph", text)


def _split_paragraph_lines(blocks: list[TextBlock]) -> list[TextBlock]:
    """Paragraphs that contain line-leading bullets ("• a<br>• b") become bullets."""
    result: list[TextBlock] = []
    for block in blocks:
        if block.kind == "heading":
            result.append(TextBlock("heading", block.text.rstrip(":").strip()))
            continue
        if block.kind == "paragraph":
            classified = _classify_text_line(block.text)
            if classified is not None:
                result.append(classified)
            continue
        text = _BULLET_PREFIX.sub("", block.text, count=1).strip()
        if text:
            result.append(TextBlock("bullet", text))
    return result


def html_to_blocks(markup: str | None) -> list[TextBlock]:
    """Parse provider HTML into blocks. Never raises on malformed markup."""
    if not markup:
        return []
    if looks_entity_escaped(markup):
        markup = html.unescape(markup)
    converter = _Converter()
    try:
        converter.feed(markup[: MAX_DESCRIPTION_CHARS * 4])
        converter.close()
    except Exception:  # noqa: BLE001 - html.parser can raise on pathological input
        converter.blocks.append(TextBlock("paragraph", _clean_inline(re.sub(r"<[^>]*>", " ", markup))))
    return _split_paragraph_lines(converter.blocks)


def text_to_blocks(value: str | None) -> list[TextBlock]:
    """Parse plain text (e.g. a pasted job description) into blocks."""
    if not value:
        return []
    blocks: list[TextBlock] = []
    for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        block = _classify_text_line(line)
        if block is not None:
            blocks.append(block)
    return blocks


def strip_tags(value: str | None) -> str:
    """Inline text without markup, e.g. a title that contains ``<strong>`` highlights."""
    if not value:
        return ""
    if looks_entity_escaped(value):
        value = html.unescape(value)
    blocks = html_to_blocks(f"<span>{value}</span>")
    return _clean_inline(" ".join(block.text for block in blocks))


def render_blocks(blocks: list[TextBlock]) -> str:
    """Plain text with blank lines between paragraphs and "- " bullets, capped in length."""
    lines: list[str] = []
    previous: BlockKind | None = None
    for block in blocks:
        if block.kind == "heading":
            if lines:
                lines.append("")
            lines.append(block.text)
        elif block.kind == "bullet":
            if previous not in ("bullet", "heading") and lines:
                lines.append("")
            lines.append(f"- {block.text}")
        else:
            if lines and previous != "heading":
                lines.append("")
            lines.append(block.text)
        previous = block.kind
    text = "\n".join(lines).strip()
    if len(text) > MAX_DESCRIPTION_CHARS:
        text = text[:MAX_DESCRIPTION_CHARS].rsplit(" ", 1)[0] + " …"
    return text


@dataclass(frozen=True)
class Section:
    heading: str | None
    blocks: tuple[TextBlock, ...]


def split_sections(blocks: list[TextBlock]) -> list[Section]:
    """Group blocks under the heading that precedes them."""
    sections: list[Section] = []
    heading: str | None = None
    current: list[TextBlock] = []
    for block in blocks:
        if block.kind == "heading":
            if current or heading is not None:
                sections.append(Section(heading, tuple(current)))
            heading = block.text
            current = []
        else:
            current.append(block)
    if current or heading is not None:
        sections.append(Section(heading, tuple(current)))
    return sections
