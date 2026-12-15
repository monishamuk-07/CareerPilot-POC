"""Turn a provider-neutral ``SourceJob`` into the values stored on a ``Job``.

Source-provided values are preferred. Values derived from text are marked as
``extracted`` in ``field_sources``, so the interface can tell them apart. When
neither the source nor the text states a value, it stays empty.
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.job_discovery.attributes import (
    PREFERRED_MARKER,
    country_from_location,
    employment_from_source,
    employment_from_title,
    extract_experience,
    extract_salary_from_lines,
    normalize_country_code,
    normalize_interval,
    parse_salary_text,
    workplace_from_description,
    workplace_from_label,
    workplace_from_source,
)
from app.job_discovery.html_text import (
    Section,
    TextBlock,
    html_to_blocks,
    render_blocks,
    split_sections,
    strip_tags,
    text_to_blocks,
)
from app.job_discovery.skills import find_skills
from app.job_discovery.urls import canonical_url, safe_public_url, url_hash
from app.job_sources.base import SourceJob
from app.models.job import ApplicationUrlKind, EmploymentType, WorkplaceType

Origin = Literal["source", "extracted", "config", "user"]

MAX_RESPONSIBILITIES = 20
MAX_ITEM_CHARS = 400
_RESPONSIBILITY_HEADINGS = re.compile(
    r"responsibilit|what you('|’)?ll (do|be doing)|what you will (do|be doing)|your role|the role|"
    r"in this role|day[\s-]to[\s-]day|duties|your impact|your mission|accountabilit|you will\b|what you('|’)?ll own",
    re.I,
)
_PREFERRED_HEADINGS = re.compile(
    r"nice[\s-]to[\s-]have|preferred|bonus|\bplus\b|desirable|would be great|good to have|extra credit|ideally",
    re.I,
)
_REQUIRED_HEADINGS = re.compile(
    r"requirement|qualification|what you('|’)?ll need|what you need|looking for|we look for|must[\s-]have|"
    r"you have|you bring|about you|who you are|skills|experience|essential|minimum|basic|you should have|"
    r"ideal candidate|what we expect|you are|you'll bring|tech stack|technologies",
    re.I,
)
_TITLE_NOISE = re.compile(
    r"\((?:m|w|f|d|x|h|all genders?|gn|divers)(?:\s*/\s*(?:m|w|f|d|x|h|divers))+\)|"
    r"\b(?:m|w|f)\s*/\s*(?:m|w|f)\s*/\s*(?:d|x)\b",
    re.I,
)
_TITLE_ABBREVIATIONS = {
    "sr": "senior", "snr": "senior", "jr": "junior", "jnr": "junior", "eng": "engineer", "engr": "engineer",
    "dev": "developer", "mgr": "manager", "assoc": "associate", "swe": "software engineer",
}
_TITLE_DROP = re.compile(r"\b(remote|hybrid|on[\s-]?site|full[\s-]?time|part[\s-]?time|contract|temporary)\b", re.I)
_COMPANY_SUFFIXES = frozenset(
    {"inc", "incorporated", "llc", "l l c", "ltd", "limited", "gmbh", "ag", "plc", "corp", "corporation", "co",
     "company", "sa", "s a", "bv", "b v", "nv", "pvt", "private", "pte", "pty", "srl", "sas", "ab", "oy", "as",
     "kg", "se", "lp", "llp", "group", "holdings"}
)


@dataclass
class NormalizedJob:
    source: str
    source_job_id: str
    feed: str
    title: str
    title_normalized: str
    company_name: str | None
    company_normalized: str | None
    company_website: str | None
    location: str | None
    location_normalized: str | None
    country: str | None
    employment_type: str
    workplace_type: str
    description: str
    description_is_snippet: bool
    responsibilities: list[str]
    required_skills: list[str]
    preferred_skills: list[str]
    skills: list[str]
    experience_min: int | None
    experience_max: int | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_interval: str | None
    salary_is_estimated: bool
    source_url: str | None
    application_url: str | None
    application_url_kind: str
    canonical_url: str | None
    canonical_url_hash: str | None
    posted_at: datetime | None
    expires_at: datetime | None
    content_hash: str
    dedup_key: str | None
    field_sources: dict[str, Any] = field(default_factory=dict)

    @property
    def payload_hash(self) -> str:
        """Changes whenever anything shown to users changes."""
        data = asdict(self)
        data.pop("feed", None)
        return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()

    def column_values(self) -> dict[str, Any]:
        """Values for the ``Job`` model (everything except the feed)."""
        data = asdict(self)
        data.pop("feed")
        return data


# ------------------------------------------------------------------ simple normalisers
def _fold(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    return "".join(char for char in value if not unicodedata.combining(char))


def clean_title(value: str) -> str:
    title = _TITLE_NOISE.sub("", strip_tags(value))
    title = re.sub(r"\s{2,}", " ", title).strip(" -–|,")
    return title[:300] or strip_tags(value)[:300]


def normalize_title_key(title: str) -> str:
    text = _fold(_TITLE_NOISE.sub(" ", title)).lower()
    text = re.sub(r"\([^)]*\)", " ", text)  # "(Remote)", "(EMEA)"
    # Trailing labels such as "- Remote" or ", Full-time" are dropped; words inside the
    # title itself ("Contract Manager") are kept.
    segments = re.split(r"\s+[-–—|]\s+|,", text)
    kept = [segments[0]] + [
        segment for segment in segments[1:] if not _TITLE_DROP.search(segment) or len(segment.split()) > 3
    ]
    text = re.sub(r"[^a-z0-9+#]+", " ", " ".join(kept))
    words = [_TITLE_ABBREVIATIONS.get(word, word) for word in text.split()]
    text = " ".join(words)
    text = re.sub(r"\b(i|ii|iii|iv)\b", lambda match: {"i": "1", "ii": "2", "iii": "3", "iv": "4"}[match.group(1)], text)
    return " ".join(text.split())[:300]


def normalize_company_key(name: str | None) -> str | None:
    if not name:
        return None
    text = _fold(name).lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = text.split()
    if words and words[0] == "the":
        words = words[1:]
    while len(words) > 1 and " ".join(words[-2:]) in _COMPANY_SUFFIXES:
        words = words[:-2]
    while len(words) > 1 and words[-1] in _COMPANY_SUFFIXES:
        words = words[:-1]
    key = " ".join(words)
    return key[:200] or None


def normalize_location_key(location: str | None) -> str | None:
    if not location:
        return None
    first = re.split(r"[,;|(]|\s+-\s+", location, maxsplit=1)[0]
    key = " ".join(re.sub(r"[^a-z0-9]+", " ", _fold(first).lower()).split())
    return key[:300] or None


def fingerprint_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _fold(text).lower())


def content_hash(description: str) -> str:
    return hashlib.sha256(" ".join(fingerprint_tokens(description)).encode("utf-8")).hexdigest()


def dedup_key(company_key: str | None, title_key: str, location_key: str | None) -> str | None:
    if not company_key or not title_key:
        return None
    raw = f"{company_key}|{title_key}|{location_key or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _origin(origin: Origin, source: str) -> dict[str, str]:
    return {"origin": origin, "source": source}


# ------------------------------------------------------------------ sections
@dataclass(frozen=True)
class DescriptionAnalysis:
    responsibilities: list[str]
    required_skills: list[str]
    preferred_skills: list[str]
    skills: list[str]
    requirement_lines: list[str]
    all_lines: list[str]


def _section_kind(heading: str | None) -> str:
    if not heading:
        return "other"
    if _PREFERRED_HEADINGS.search(heading):
        return "preferred"
    lowered = heading.lower()
    if lowered.startswith(("about us", "about the", "about our", "who we are", "our ")):
        return "other"  # company or role introduction, not a list of duties
    if _RESPONSIBILITY_HEADINGS.search(heading):
        return "responsibilities"
    if _REQUIRED_HEADINGS.search(heading):
        return "required"
    return "other"


def section_kind(heading: str | None) -> str:
    """Classify a description heading: "responsibilities", "required", "preferred", or "other"."""
    return _section_kind(heading)


def analyse_blocks(title: str, blocks: list[TextBlock]) -> DescriptionAnalysis:
    sections: list[Section] = split_sections(blocks)
    responsibilities: list[str] = []
    required: list[str] = []
    preferred: list[str] = []
    requirement_lines: list[str] = []
    all_lines: list[str] = [block.text for block in blocks]

    for section in sections:
        kind = _section_kind(section.heading)
        lines = [block.text for block in section.blocks]
        if kind == "responsibilities":
            bullets = [block.text for block in section.blocks if block.kind == "bullet"] or lines[:5]
            responsibilities.extend(item[:MAX_ITEM_CHARS] for item in bullets)
        elif kind in {"required", "preferred"}:
            for line in lines:
                target = preferred if kind == "preferred" or PREFERRED_MARKER.search(line) else required
                target.extend(find_skills(line))
                if target is required:
                    requirement_lines.append(line)
        else:
            # Optional skills mentioned anywhere ("Kafka is a plus") are still preferred.
            for line in lines:
                if PREFERRED_MARKER.search(line):
                    preferred.extend(find_skills(line))

    if not requirement_lines:
        # No requirement section: experience statements can be anywhere in the text.
        requirement_lines = all_lines

    def unique(items: list[str]) -> list[str]:
        return list(dict.fromkeys(items))

    required_unique = unique(required)
    preferred_unique = [skill for skill in unique(preferred) if skill not in required_unique]
    every_skill = unique(find_skills(title) + find_skills("\n".join(all_lines)))
    return DescriptionAnalysis(
        responsibilities=unique(responsibilities)[:MAX_RESPONSIBILITIES],
        required_skills=required_unique,
        preferred_skills=preferred_unique,
        skills=every_skill,
        requirement_lines=requirement_lines,
        all_lines=all_lines,
    )


# ------------------------------------------------------------------ main entry point
def description_blocks(job: SourceJob) -> list[TextBlock]:
    blocks = html_to_blocks(job.description_html) if job.description_html else text_to_blocks(job.description_text)
    for heading, content in job.sections:
        heading_text = strip_tags(heading)
        if heading_text:
            blocks.append(TextBlock("heading", heading_text))
        blocks.extend(html_to_blocks(content))
    return blocks


def normalize_source_job(job: SourceJob, *, field_origin: Origin = "source") -> NormalizedJob:
    """Normalise one listing. ``field_origin`` is "user" for manual jobs."""
    source = job.source
    fields: dict[str, Any] = {}
    title = clean_title(job.title)
    title_key = normalize_title_key(title)
    blocks = description_blocks(job)
    description = render_blocks(blocks)
    analysis = analyse_blocks(title, blocks)

    company = " ".join(job.company_name.split())[:200] if job.company_name else None
    if company:
        fields["company_name"] = _origin("config" if job.company_name_from_config else field_origin, source)
    location = " ".join(job.location.split())[:300] if job.location else None
    if location:
        fields["location"] = _origin(field_origin, source)

    country = normalize_country_code(job.country)
    if country:
        fields["country"] = _origin(field_origin, source)
    else:
        country = country_from_location(location)
        if country:
            fields["country"] = _origin("extracted", source)

    employment = employment_from_source(job.employment_type)
    if employment:
        fields["employment_type"] = _origin(field_origin, source)
    else:
        employment = employment_from_title(title)
        if employment:
            fields["employment_type"] = _origin("extracted", source)

    workplace = workplace_from_source(job.workplace_type)
    if workplace:
        fields["workplace_type"] = _origin(field_origin, source)
    else:
        workplace = workplace_from_label(location, title) or workplace_from_description(description)
        if workplace:
            fields["workplace_type"] = _origin("extracted", source)

    experience = extract_experience(analysis.requirement_lines)
    if experience:
        fields["experience"] = _origin("extracted", source)

    salary_min = salary_max = None
    salary_currency = salary_interval = None
    salary_estimated = False
    if job.salary and (job.salary.min is not None or job.salary.max is not None):
        salary_min, salary_max = job.salary.min, job.salary.max
        salary_currency = (job.salary.currency or "").upper()[:3] or None
        interval = normalize_interval(job.salary.interval)
        salary_interval = interval.value if interval else None
        salary_estimated = job.salary.is_estimated
        fields["salary"] = _origin(field_origin, source)
    else:
        parsed = None
        if job.salary and job.salary.text:
            parsed = parse_salary_text(job.salary.text, country, require_currency=False)
            if parsed:
                fields["salary"] = _origin(field_origin, source)
        if parsed is None:
            parsed = extract_salary_from_lines(analysis.all_lines, country)
            if parsed:
                fields["salary"] = _origin("extracted", source)
        if parsed:
            salary_min, salary_max = parsed.minimum, parsed.maximum
            salary_currency = parsed.currency
            salary_interval = parsed.interval.value if parsed.interval else None
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        salary_min, salary_max = salary_max, salary_min

    if analysis.skills:
        fields["skills"] = _origin("extracted", source)
    if analysis.responsibilities:
        fields["responsibilities"] = _origin("extracted", source)
    if job.posted_at:
        fields["posted_at"] = _origin("source", source)
    fields["description"] = _origin(field_origin, source)

    application_url = safe_public_url(job.application_url)
    if application_url is None:
        url_kind = ApplicationUrlKind.NONE.value
    elif field_origin == "user":
        url_kind = ApplicationUrlKind.UNVERIFIED.value
    else:
        url_kind = job.application_url_kind
    canonical = canonical_url(job.source_url or job.application_url) if url_kind == "employer" else None
    company_key = normalize_company_key(company)
    location_key = normalize_location_key(location)

    return NormalizedJob(
        source=source,
        source_job_id=job.source_job_id,
        feed=job.feed,
        title=title,
        title_normalized=title_key or title.lower()[:300],
        company_name=company,
        company_normalized=company_key,
        company_website=safe_public_url(job.company_website),
        location=location,
        location_normalized=location_key,
        country=country,
        employment_type=(employment or EmploymentType.UNKNOWN).value,
        workplace_type=(workplace or WorkplaceType.UNKNOWN).value,
        description=description,
        description_is_snippet=job.description_is_snippet,
        responsibilities=analysis.responsibilities,
        required_skills=analysis.required_skills,
        preferred_skills=analysis.preferred_skills,
        skills=analysis.skills,
        experience_min=experience.minimum if experience else None,
        experience_max=experience.maximum if experience else None,
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        salary_interval=salary_interval,
        salary_is_estimated=salary_estimated,
        source_url=safe_public_url(job.source_url),
        application_url=application_url,
        application_url_kind=url_kind,
        canonical_url=canonical,
        canonical_url_hash=url_hash(canonical),
        posted_at=job.posted_at,
        expires_at=job.expires_at,
        content_hash=content_hash(description),
        dedup_key=dedup_key(company_key, title_key, location_key),
        field_sources=fields,
    )
