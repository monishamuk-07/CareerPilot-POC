"""Small, deterministic text helpers shared by the ATS analyzer.

Tokens are lower-cased content words with a light suffix stemmer, so "building
data pipelines" and "built a pipeline for data" share "build"/"pipeline"/"data".
Nothing here is language-model based; the same text always gives the same tokens.
"""

import hashlib
import re
import unicodedata
from collections.abc import Iterable

WORD_PATTERN = re.compile(r"[a-z][a-z0-9+#]*(?:[.'][a-z0-9]+)*")
_SPACES = re.compile(r"\s+")

STOPWORDS = frozenset(
    """
    a about above across after again against all also am an and any are as at be because been before being
    below between both but by can could did do does doing done down during each either etc ever every few
    for from further get gets getting had has have having he her here hers him his how i if in into is it its
    itself just least less let like ll made make makes making many may me might more most much must my
    need needs new no nor not now of off often on once one only or other others our ours out over own per
    please plus quite rather re really role roles s same see seek seeking she should so some such t than
    that the their theirs them then there these they this those through thus to too toward towards under
    until up upon us use used uses using ve very via want wants was way we well were what when where which
    while who whom whose why will with within without work works working would yet you your yours
    ability able across along among around based candidate candidates company team teams job position
    opportunity opportunities including include includes strong excellent good great ideal looking responsible
    responsibilities requirement requirements required preferred qualification qualifications experience
    experienced years year knowledge understanding skills skill etc e.g i.e day days environment
    """.split()
)


def normalize_space(text: str) -> str:
    return _SPACES.sub(" ", unicodedata.normalize("NFKC", text)).strip()


def key(text: str) -> str:
    """Case- and spacing-insensitive key used to deduplicate keywords."""
    return " ".join(normalize_space(text).casefold().replace("-", " ").replace("_", " ").split())


def stem(word: str) -> str:
    """A deliberately light stemmer: plural and common verb endings only."""
    if len(word) <= 4 or not word.isalpha():
        return word
    for suffix, replacement in (("ies", "y"), ("ied", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            base = word[: len(word) - len(suffix)] + replacement
            if suffix == "es" and not base.endswith(("ss", "sh", "ch", "x", "z")):
                base = word[:-1]  # "pipelines" -> "pipeline", "classes" -> "class"
            if suffix in ("ing", "ed") and len(base) > 2 and base[-1] == base[-2] and base[-1] not in "lsz":
                base = base[:-1]  # "running" -> "run"
            return base
    return word


def content_tokens(text: str | None) -> set[str]:
    """Stemmed content words of ``text`` (stopwords removed)."""
    if not text:
        return set()
    words = WORD_PATTERN.findall(normalize_space(text).casefold())
    return {stem(word) for word in words if word not in STOPWORDS and len(word) > 1}


def fingerprint(*parts: object) -> str:
    """Stable SHA-256 over the given parts (used for content fingerprints)."""
    digest = hashlib.sha256()
    for part in parts:
        digest.update(repr(part).encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def unique(items: Iterable[str]) -> list[str]:
    """Order-preserving, case-insensitive de-duplication."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        item_key = key(item)
        if item_key and item_key not in seen:
            seen.add(item_key)
            result.append(item)
    return result


def truncate(text: str, limit: int) -> str:
    text = normalize_space(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"
