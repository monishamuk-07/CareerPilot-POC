"""Normalise extracted resume text without changing its meaning.

Cleaning only removes formatting noise: odd Unicode forms, control and
zero-width characters, bullet glyphs, separator lines, dot leaders, page
numbers, and repeated page headers/footers. Words are never rewritten.
"""

import re
import unicodedata
from collections import Counter

# Bullet glyphs, including private-use characters produced by Symbol/Wingdings fonts.
_BULLETS = "•●▪◦‣∙·■□◆◇►▶▸➢➤➣✓✔✗⁃∗○◉⦿⚫\uf0b7\uf0a7\uf076\uf0d8\uf0fc\uf0a8\uf0e0"
_BULLET_PREFIX = re.compile(rf"^\s*(?:[{re.escape(_BULLETS)}]|[-*–—](?=\s))\s*")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
_SEPARATOR_LINE = re.compile(r"^[\s\-_=*~.·•|#+<>/\\]{3,}$")
_LEADER_RUN = re.compile(r"([.\-_=*~·•])\1{3,}")
_SPACES = re.compile(r"[ \t\f\v]+")
_PAGE_MARKER = re.compile(r"^(?:page\s*\d+(?:\s*(?:of|/)\s*\d+)?|\d+\s*/\s*\d+|-\s*\d+\s*-)$", re.I)
_MANY_BLANKS = re.compile(r"\n{3,}")


def _strip_control(text: str) -> str:
    return "".join(
        ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C" or ch in _BULLETS
    )


def clean_line(line: str) -> str | None:
    """Return a cleaned line, "" for a blank line, or None to drop the line."""
    line = _SPACES.sub(" ", line).strip()
    if not line:
        return ""
    if _SEPARATOR_LINE.fullmatch(line) or _PAGE_MARKER.fullmatch(line):
        return None
    had_bullet = bool(_BULLET_PREFIX.match(line))
    if had_bullet:
        line = _BULLET_PREFIX.sub("", line)
    line = _SPACES.sub(" ", _LEADER_RUN.sub(" ", line)).strip()
    if not line:
        return None
    return f"- {line}" if had_bullet else line


def clean_text(raw: str, max_chars: int | None = None) -> str:
    """Normalise whitespace and remove formatting artefacts."""
    # NFKC folds ligatures (ﬁ → fi), full-width forms, and non-breaking spaces.
    text = unicodedata.normalize("NFKC", raw).translate(_ZERO_WIDTH)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _strip_control(text)

    lines: list[str] = []
    for line in text.split("\n"):
        cleaned = clean_line(line)
        if cleaned is not None:
            lines.append(cleaned)
    text = _MANY_BLANKS.sub("\n\n", "\n".join(lines)).strip()

    if max_chars is not None and len(text) > max_chars:
        cut = text.rfind("\n", 0, max_chars)
        text = text[: cut if cut > max_chars // 2 else max_chars].rstrip()
    return text


def remove_repeated_page_lines(pages: list[str]) -> list[str]:
    """Drop running headers/footers that repeat at the top or bottom of every page.

    The first occurrence is kept, so a name in a running header is not lost.
    """
    if len(pages) < 2:
        return pages
    edge_lines: list[set[str]] = []
    for page in pages:
        lines = [line.strip() for line in page.split("\n") if line.strip()]
        edges = {line for line in lines[:2] + lines[-2:] if len(line) <= 100}
        edge_lines.append(edges)
    counts = Counter(line for edges in edge_lines for line in edges)
    repeated = {line for line, count in counts.items() if count == len(pages)}
    if not repeated:
        return pages

    result: list[str] = []
    seen: set[str] = set()
    for page in pages:
        kept: list[str] = []
        for line in page.split("\n"):
            key = line.strip()
            if key in repeated:
                if key in seen:
                    continue
                seen.add(key)
            kept.append(line)
        result.append("\n".join(kept))
    return result
