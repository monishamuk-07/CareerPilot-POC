"""Deterministic job-description analysis.

Builds on the Phase 4 job pipeline (section detection, the curated skill
vocabulary, experience parsing) and adds what an ATS check needs on top:

* required vs preferred classification for skills, domain terms and education;
* programming languages vs tools and frameworks;
* domain terminology (acronyms and product terms that are not in the skill
  vocabulary, e.g. HIPAA, GAAP, SaaS), taken only from requirement lines;
* education requirements, including "or equivalent experience".

Only what the text states is reported. Nothing is inferred from the job title,
seniority words, or typical requirements for similar roles.
"""

import re
from dataclasses import dataclass

from app.ats.schemas import DomainTerm, EducationRequirement, ExperienceRequirement, JDRequirements
from app.ats.text import key, normalize_space, truncate, unique
from app.job_discovery.attributes import PREFERRED_MARKER, extract_experience
from app.job_discovery.html_text import TextBlock, html_to_blocks, split_sections, text_to_blocks
from app.job_discovery.normalization import MAX_RESPONSIBILITIES, section_kind
from app.job_discovery.skills import find_skills, is_programming_language, skill_mentions
from app.models.job import Job

MAX_DOMAIN_TERMS = 25
MAX_EDUCATION_LINES = 5
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HTML_HINT = re.compile(r"<\s*(p|div|li|ul|ol|br|h[1-6]|strong|b|span)\b[^>]*>", re.I)
_LETTER = re.compile(r"[^\W\d_]")

# "Must", "required", "you have" ... mark requirement lines in descriptions without section headings.
REQUIRED_MARKER = re.compile(
    r"\b(must|required|requirement|need(ed|s)? to have|you have|you('|’)ll have|you bring|proficien\w*|"
    r"expertise (in|with)|experience (in|with)|knowledge of|familiarity with|hands[\s-]on)\b",
    re.I,
)

# Acronyms and mixed-case product terms (HIPAA, GAAP, SaaS, B2B). Two or more capitals.
_DOMAIN_TOKEN = re.compile(r"(?<![\w.+#/-])(?=[A-Za-z0-9&/+-]*[A-Z][A-Za-z0-9&/+-]*[A-Z])[A-Za-z][A-Za-z0-9&+]{1,9}(?![\w+#])")
_DOMAIN_STOP = frozenset(
    """
    US USA UK EU EMEA APAC LATAM NA CEO CTO CFO COO CIO VP SVP EVP HR PTO OTE DEI EEO EOE FAQ OK AM PM ASAP WFH FT PT
    YOE BS BA MS MA MSC BSC PHD MBA GPA LLC INC LTD PLC GMBH CV ID IT AND OR THE NOTE TBD NB II III IV IQ PS FYI
    EST PST CET GMT UTC IST JD QA AI
    """.split()
)

EDUCATION_PATTERNS: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    ("doctorate", 5, re.compile(r"\b(ph\.?\s?d\.?|doctorate|doctoral degree)(?![a-z])", re.I)),
    ("master", 4, re.compile(r"\b(master'?s|masters|m\.\s?sc?\.?|msc|m\.?\s?tech|m\.?\s?eng|mba)(?![a-z])", re.I)),
    ("bachelor", 3, re.compile(
        r"\b(bachelor'?s|bachelors|b\.\s?sc?\.?|bsc|b\.?\s?tech|b\.\s?e\.|b\.\s?a\.|undergraduate degree)(?![a-z])"
        r"|\b(bs|ba)\s*/\s*(ms|ma|bs|ba)\b|\b(bs|ba) (degree|in)\b",
        re.I,
    )),
    ("associate", 2, re.compile(r"\bassociate'?s? degree\b", re.I)),
    ("diploma", 1, re.compile(r"\b(diploma|high school|ged)\b", re.I)),
    ("degree", 3, re.compile(r"\b(degree|graduate of|university graduate)\b", re.I)),
)
# Text allowed between two skills of one "either/or" list: "A or B", "A, B or C", "A, B, or C".
_ALTERNATIVE_GAP = re.compile(r"\s*(,|,?\s*or)\s*", re.I)
_OR = re.compile(r"\bor\b", re.I)
_EQUIVALENT = re.compile(r"\bor equivalent\b|\bequivalent (practical |professional |work )?experience\b", re.I)


class InvalidJobDescription(ValueError):
    """The pasted text cannot be analysed. ``code`` is safe to show and to store."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def clean_job_description(text: str, *, min_chars: int, max_chars: int) -> str:
    """Validate a pasted description and return it with control characters removed."""
    if not isinstance(text, str):
        raise InvalidJobDescription("jd_invalid", "The job description must be text.")
    cleaned = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    if not cleaned:
        raise InvalidJobDescription("jd_empty", "Paste the job description to analyse.")
    if len(cleaned) > max_chars:
        raise InvalidJobDescription("jd_too_long", f"The job description must be at most {max_chars:,} characters.")
    if len(cleaned) < min_chars:
        raise InvalidJobDescription(
            "jd_too_short", f"The job description is too short. Paste at least {min_chars} characters of it."
        )
    words = re.findall(r"[^\W_]{2,}", cleaned)
    visible = [ch for ch in cleaned if not ch.isspace()]
    letters = len(_LETTER.findall(cleaned))
    if len(words) < 20 or (visible and letters / len(visible) < 0.5):
        raise InvalidJobDescription(
            "jd_malformed", "This does not look like a job description. Paste the full text of the posting."
        )
    return cleaned


def text_blocks(text: str) -> list[TextBlock]:
    return html_to_blocks(text) if _HTML_HINT.search(text) else text_to_blocks(text)


def _guess_title(blocks: list[TextBlock]) -> str | None:
    """The first line, when it reads like a title ("Senior Data Engineer"), else None."""
    for block in blocks[:1]:
        text = block.text.strip()
        if 1 <= len(text.split()) <= 10 and len(text) <= 120 and not text.endswith((".", "!", "?", ":")):
            return text
    return None


@dataclass
class ClassifiedLines:
    required: list[str]
    preferred: list[str]
    responsibilities: list[str]
    other: list[str]
    structured: bool


def classify_lines(blocks: list[TextBlock]) -> ClassifiedLines:
    lines = ClassifiedLines([], [], [], [], structured=False)
    for section in split_sections(blocks):
        kind = section_kind(section.heading)
        texts = [block.text for block in section.blocks]
        if kind in {"required", "preferred"}:
            lines.structured = True
            for text in texts:
                (lines.preferred if kind == "preferred" or PREFERRED_MARKER.search(text) else lines.required).append(text)
        elif kind == "responsibilities":
            bullets = [block.text for block in section.blocks if block.kind == "bullet"] or texts[:5]
            lines.responsibilities.extend(bullets)
            lines.other.extend(text for text in texts if text not in bullets)
        else:
            lines.other.extend(texts)
    return lines


def _domain_terms(lines: ClassifiedLines, skills: set[str]) -> list[DomainTerm]:
    sources: list[tuple[str, str]] = []
    if lines.structured:
        sources.extend((line, "required") for line in lines.required)
        sources.extend((line, "preferred") for line in lines.preferred)
        sources.extend((line, "preferred") for line in lines.other if PREFERRED_MARKER.search(line))
    else:  # no requirement headings: only lines that read as requirements count
        for line in lines.other + lines.responsibilities:
            if PREFERRED_MARKER.search(line):
                sources.append((line, "preferred"))
            elif REQUIRED_MARKER.search(line):
                sources.append((line, "required"))

    skill_keys = {key(skill) for skill in skills}
    found: dict[str, DomainTerm] = {}
    for line, importance in sources:
        for match in _DOMAIN_TOKEN.finditer(line):
            term = match.group(0).strip("&+-")
            term_key = key(term)
            if len(term) < 2 or term.upper() in _DOMAIN_STOP or term_key in skill_keys or find_skills(term):
                continue
            current = found.get(term_key)
            if current is None:
                found[term_key] = DomainTerm(term=term, importance=importance)  # type: ignore[arg-type]
            elif importance == "required" and current.importance == "preferred":
                found[term_key] = DomainTerm(term=current.term, importance="required")
    return list(found.values())[:MAX_DOMAIN_TERMS]


def _education(lines: ClassifiedLines) -> list[EducationRequirement]:
    candidates: list[tuple[str, str]] = []
    if lines.structured:
        candidates.extend((line, "required") for line in lines.required)
        candidates.extend((line, "preferred") for line in lines.preferred)
    else:
        candidates.extend((line, "required") for line in lines.other + lines.responsibilities)

    result: list[EducationRequirement] = []
    seen: set[str] = set()
    for line, importance in candidates:
        levels = [(rank, level) for level, rank, pattern in EDUCATION_PATTERNS if pattern.search(line)]
        if not levels:
            continue
        named = [item for item in levels if item[1] != "degree"]
        _rank, level = min(named or levels)  # "Bachelor's or Master's" -> bachelor (the minimum)
        if PREFERRED_MARKER.search(line):
            importance = "preferred"
        text = truncate(line, 300)
        if key(text) in seen:
            continue
        seen.add(key(text))
        result.append(
            EducationRequirement(
                level=level,  # type: ignore[arg-type]
                text=text,
                importance=importance,  # type: ignore[arg-type]
                allows_equivalent_experience=bool(_EQUIVALENT.search(line)),
            )
        )
    return result[:MAX_EDUCATION_LINES]


def _alternatives(lines: list[str], required: list[str], preferred: list[str]) -> list[list[str]]:
    """Groups of skills a requirement line offers as alternatives ("Experience with Snowflake or BigQuery").

    Conservative: skills must be joined only by commas and "or" (with at least one "or"), all members must
    have the same importance, and a skill that the job also asks for on its own elsewhere is not excused.
    "/" is not treated as "or" ("HTML/CSS" usually means both).
    """
    groups: list[list[str]] = []
    alone: set[str] = set()
    for line in lines:
        chain: list[str] = []
        has_or = False
        previous_end: int | None = None

        def close() -> None:
            if len(chain) >= 2 and has_or:
                groups.append(list(dict.fromkeys(chain)))
            else:
                alone.update(chain)

        for start, end, name in skill_mentions(line):
            gap = line[previous_end:start] if previous_end is not None else None
            if gap is not None and _ALTERNATIVE_GAP.fullmatch(gap):
                chain.append(name)
                has_or = has_or or bool(_OR.search(gap))
            else:
                close()
                chain, has_or = [name], False
            previous_end = end
        close()
    importance = {name: "required" for name in required} | {name: "preferred" for name in preferred}
    result: list[list[str]] = []
    for group in groups:
        if len(group) < 2 or any(name in alone or name not in importance for name in group):
            continue
        if len({importance[name] for name in group}) == 1 and group not in result:
            result.append(group)
    # A skill belongs to at most one group; later overlapping groups are dropped.
    seen: set[str] = set()
    disjoint = []
    for group in result:
        if not seen & set(group):
            disjoint.append(group)
            seen.update(group)
    return disjoint


def analyze_job_description(
    text: str,
    *,
    title: str | None = None,
    is_snippet: bool = False,
    known_required: list[str] | None = None,
    known_preferred: list[str] | None = None,
    known_responsibilities: list[str] | None = None,
    known_experience: tuple[int | None, int | None] | None = None,
) -> JDRequirements:
    """Analyse one description. ``known_*`` are values already stored on a job (Phase 4)."""
    blocks = text_blocks(text)
    title = normalize_space(title) if title else _guess_title(blocks)
    lines = classify_lines(blocks)

    required: list[str] = list(known_required or [])
    preferred: list[str] = list(known_preferred or [])
    for line in lines.required:
        required.extend(find_skills(line))
    for line in lines.preferred:
        preferred.extend(find_skills(line))
    for line in lines.other + lines.responsibilities:
        if PREFERRED_MARKER.search(line):
            preferred.extend(find_skills(line))
    required = unique(required)
    required_keys = {key(skill) for skill in required}
    preferred = [skill for skill in unique(preferred) if key(skill) not in required_keys]

    every = unique([*(find_skills(title) if title else []), *find_skills("\n".join(block.text for block in blocks)),
                    *required, *preferred])
    languages = [skill for skill in every if is_programming_language(skill)]
    tools = [skill for skill in every if not is_programming_language(skill)]

    experience: ExperienceRequirement | None = None
    if known_experience and (known_experience[0] is not None or known_experience[1] is not None):
        experience = ExperienceRequirement(min_years=known_experience[0], max_years=known_experience[1])
    else:
        source_lines = lines.required if lines.structured else [block.text for block in blocks]
        stated = extract_experience(source_lines)
        if stated is not None:
            experience = ExperienceRequirement(min_years=stated.minimum, max_years=stated.maximum)

    responsibilities = unique(list(known_responsibilities or []) + lines.responsibilities)
    requirements = JDRequirements(
        job_title=title,
        required_skills=required,
        preferred_skills=preferred,
        technical_keywords=every,
        programming_languages=languages,
        tools_and_frameworks=tools,
        domain_terms=_domain_terms(lines, set(every)),
        experience=experience,
        education=_education(lines),
        responsibilities=[truncate(item, 400) for item in responsibilities][:MAX_RESPONSIBILITIES],
        alternatives=_alternatives(
            lines.required + lines.preferred
            + [line for line in lines.other + lines.responsibilities if PREFERRED_MARKER.search(line)],
            required, preferred,
        ),
        description_is_snippet=is_snippet,
    )
    requirements.warnings = requirement_warnings(requirements, structured=lines.structured)
    return requirements


def requirement_warnings(requirements: JDRequirements, *, structured: bool) -> list[str]:
    warnings: list[str] = []
    if requirements.description_is_snippet:
        warnings.append(
            "Only a short excerpt of this job description is available, so its requirements may be incomplete."
        )
    if requirements.is_empty:
        warnings.append("No recognisable requirements were found in the job description.")
    elif not structured and not requirements.required_skills:
        warnings.append(
            "The description has no clear requirements section, so skills mentioned anywhere in it are compared."
        )
    return warnings


def requirements_from_job(job: Job) -> JDRequirements:
    """Requirements of a stored job, reusing what job discovery already extracted."""
    return analyze_job_description(
        job.description or "",
        title=job.title,
        is_snippet=job.description_is_snippet,
        known_required=list(job.required_skills or []),
        known_preferred=list(job.preferred_skills or []),
        known_responsibilities=list(job.responsibilities or []),
        known_experience=(job.experience_min, job.experience_max),
    )
