"""Resume structure and readability checks.

Every check works on what the parsing pipeline really provides: the text
extracted from the file, recognised section headings, the page count, and (when
available) the AI extraction's structured entries. Visual layout (columns,
tables, text boxes, images, headers and footers) is not visible in that text and
is never judged here.

Each check returns ``pass``, ``warning``, ``fail`` or ``not_applicable`` with a
weight. The structure component of the score is the weighted share of passed
checks (a warning counts half); not-applicable checks are left out.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from app.ats.resume_facts import HEADER, ResumeFacts
from app.ats.text import STOPWORDS
from app.parsers.contact_details import find_contact_details
from app.schemas.resume_extraction import SKILL_CATEGORIES

CheckStatus = Literal["pass", "warning", "fail", "not_applicable"]
STATUS_VALUE = {"pass": 1.0, "warning": 0.5, "fail": 0.0}

LONG_SECTION_WORDS = 700
LONG_BULLET_WORDS = 45
LONG_RESUME_WORDS = 1600
MAX_PAGES = 3
MIN_CHARS_PER_PAGE = 400
MIN_IMPACT_SHARE = 0.3
STUFFING_MIN_COUNT = 12
STUFFING_SHARE = 0.04
MAX_SKILL_ITEMS = 60

_MONTH_NAME_DATE = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+'?(19|20)\d{2}\b", re.I
)
_NUMERIC_DATE = re.compile(r"\b(0?[1-9]|1[0-2])\s*[/.-]\s*(19|20)\d{2}\b")
_ISO_DATE = re.compile(r"\b(19|20)\d{2}-(0[1-9]|1[0-2])\b")
_GARBLED = re.compile("[�-]")
_WORD = re.compile(r"[a-z][a-z0-9+#]{2,}")


@dataclass(frozen=True)
class StructureCheck:
    id: str
    label: str
    status: CheckStatus
    message: str
    weight: float
    details: dict[str, Any] = field(default_factory=dict)


def structure_score(checks: list[StructureCheck]) -> float:
    counted = [check for check in checks if check.status in STATUS_VALUE]
    total = sum(check.weight for check in counted)
    if not total:
        return 0.0
    value = sum(check.weight * STATUS_VALUE[check.status] for check in counted) / total
    return round(100.0 * value, 1)


def _check(id_: str, label: str, status: CheckStatus, message: str, weight: float, **details: Any) -> StructureCheck:
    return StructureCheck(id_, label, status, message, weight, details)


# --------------------------------------------------------------------------- individual checks
def _contact(facts: ResumeFacts) -> StructureCheck:
    contacts = find_contact_details(facts.text)
    # Only booleans are kept: the contact details themselves are never stored with the analysis.
    found = {"email": contacts.email is not None, "phone": contacts.phone is not None,
             "profile_link": bool(contacts.linkedin_url or contacts.github_url or contacts.portfolio_url)}
    if found["email"] and found["phone"]:
        return _check("contact_info", "Contact details", "pass",
                      "An email address and a phone number were found in the text.", 2.0, **found)
    if found["email"] or found["phone"]:
        missing = "phone number" if found["email"] else "email address"
        return _check("contact_info", "Contact details", "warning",
                      f"No {missing} was found in the text. Put contact details in the main body, not only in a "
                      "header, footer or image.", 2.0, **found)
    return _check("contact_info", "Contact details", "fail",
                  "No email address or phone number was found in the extracted text. If they are in a header, "
                  "footer, text box or image, many systems will not read them.", 2.0, **found)


def _headings(facts: ResumeFacts) -> StructureCheck:
    names = sorted(facts.headed_sections)
    if len(names) >= 3:
        return _check("section_headings", "Standard section headings", "pass",
                      f"{len(names)} standard section headings were recognised.", 1.5, sections=names)
    if names:
        return _check("section_headings", "Standard section headings", "warning",
                      "Only a few standard headings were recognised. Use plain headings such as Summary, Skills, "
                      "Experience, Education and Projects.", 1.5, sections=names)
    return _check("section_headings", "Standard section headings", "fail",
                  "No standard section headings were recognised in the text. Parsers rely on headings such as "
                  "Experience, Education and Skills to sort your information.", 1.5, sections=names)


def _presence(facts: ResumeFacts) -> list[StructureCheck]:
    checks: list[StructureCheck] = []
    has = facts.has_section
    checks.append(
        _check("summary", "Professional summary", "pass", "A professional summary was found.", 1.0)
        if has("summary")
        else _check("summary", "Professional summary", "warning",
                    "No professional summary was found. A short summary aimed at the target role helps readers "
                    "and keyword matching.", 1.0)
    )
    checks.append(
        _check("skills_section", "Skills section", "pass", "A skills section was found.", 2.0)
        if has("skills")
        else _check("skills_section", "Skills section", "fail",
                    "No skills section was found. A dedicated, plainly titled skills section is the most reliable "
                    "place for keyword matching.", 2.0)
    )
    if has("experience"):
        checks.append(_check("work_experience", "Work experience", "pass", "A work experience section was found.", 2.0))
    elif has("projects"):
        checks.append(_check("work_experience", "Work experience", "warning",
                             "No work experience section was found; projects are listed instead. Add internships or "
                             "relevant roles under an Experience heading if you have any.", 2.0))
    else:
        checks.append(_check("work_experience", "Work experience", "fail",
                             "No work experience or projects were found.", 2.0))
    checks.append(
        _check("education", "Education", "pass", "An education section was found.", 1.5)
        if has("education")
        else _check("education", "Education", "warning", "No education section was found.", 1.5)
    )
    if has("projects"):
        checks.append(_check("projects", "Projects", "pass", "A projects section was found.", 0.5))
    elif not has("experience"):
        checks.append(_check("projects", "Projects", "warning",
                             "No projects were found. Without work experience, projects are the main evidence of "
                             "your skills.", 0.5))
    else:
        checks.append(_check("projects", "Projects", "not_applicable",
                             "No projects section. This is optional when you have work experience.", 0.0))
    checks.append(
        _check("certifications", "Certifications", "pass", "A certifications section was found.", 0.5)
        if has("certifications")
        else _check("certifications", "Certifications", "not_applicable",
                    "No certifications section (optional).", 0.0)
    )
    return checks


def _dates(facts: ResumeFacts, today: date) -> StructureCheck:
    styles = {
        name for name, pattern in (("month_name", _MONTH_NAME_DATE), ("numeric", _NUMERIC_DATE), ("iso", _ISO_DATE))
        if pattern.search(facts.text)
    }
    data = facts.data
    if data is None or not data.work_experience:
        if len(styles) > 1:
            return _check("date_consistency", "Date consistency", "warning",
                          "Dates are written in more than one format. Use one format throughout, e.g. \"Mar 2021\".",
                          1.5, formats=sorted(styles))
        return _check("date_consistency", "Date consistency", "not_applicable",
                      "Work dates could not be checked: no structured work entries are available.", 0.0,
                      formats=sorted(styles))

    now = today.year * 12 + today.month
    undated = reversed_ = future = 0
    for entry in data.work_experience:
        if not entry.start_date or (not entry.end_date and not entry.is_current):
            undated += 1
            continue
        start = int(entry.start_date[:4]) * 12 + (int(entry.start_date[5:7]) if len(entry.start_date) == 7 else 1)
        if start > now:
            future += 1
        if entry.end_date and not entry.is_current:
            end = int(entry.end_date[:4]) * 12 + (int(entry.end_date[5:7]) if len(entry.end_date) == 7 else 12)
            if end < start:
                reversed_ += 1
    details = {"entries": len(data.work_experience), "undated": undated, "end_before_start": reversed_,
               "future_start": future, "formats": sorted(styles)}
    problems: list[str] = []
    if undated:
        problems.append(f"{undated} role(s) without a clear start and end date")
    if reversed_:
        problems.append(f"{reversed_} role(s) ending before they start")
    if future:
        problems.append(f"{future} role(s) starting in the future")
    if len(styles) > 1:
        problems.append("dates written in more than one format")
    if not problems:
        return _check("date_consistency", "Date consistency", "pass", "Work dates are complete and consistent.",
                      1.5, **details)
    status: CheckStatus = "fail" if undated * 2 > len(data.work_experience) or reversed_ else "warning"
    return _check("date_consistency", "Date consistency", status,
                  "Check your dates: " + "; ".join(problems) + ".", 1.5, **details)


def _empty_sections(facts: ResumeFacts) -> StructureCheck:
    empty = sorted({section.name for section in facts.sections if section.heading and not section.lines})
    incomplete = 0
    if facts.data is not None:
        incomplete += sum(1 for entry in facts.data.work_experience if not entry.job_title or not entry.company)
        incomplete += sum(1 for entry in facts.data.education if not entry.institution and not entry.degree)
    if not empty and not incomplete:
        return _check("empty_sections", "Empty or incomplete sections", "pass",
                      "No empty sections or incomplete entries were found.", 1.0)
    parts = []
    if empty:
        parts.append("empty sections: " + ", ".join(empty))
    if incomplete:
        parts.append(f"{incomplete} entr{'y' if incomplete == 1 else 'ies'} missing a title, employer or institution")
    return _check("empty_sections", "Empty or incomplete sections", "warning",
                  "Found " + "; ".join(parts) + ".", 1.0, empty_sections=empty, incomplete_entries=incomplete)


def _length(facts: ResumeFacts) -> StructureCheck:
    long_sections = sorted({s.name for s in facts.sections if s.name != HEADER and s.word_count > LONG_SECTION_WORDS})
    long_bullets = sum(1 for line in facts.experience_bullets() if len(line.split()) > LONG_BULLET_WORDS)
    words = len(facts.text.split())
    pages = facts.page_count
    problems: list[str] = []
    if long_sections:
        problems.append("very long sections: " + ", ".join(long_sections))
    if long_bullets:
        problems.append(f"{long_bullets} bullet(s) over {LONG_BULLET_WORDS} words")
    if pages is not None and pages > MAX_PAGES:
        problems.append(f"{pages} pages")
    elif words > LONG_RESUME_WORDS:
        problems.append(f"about {words} words in total")
    details = {"words": words, "pages": pages, "long_sections": long_sections, "long_bullets": long_bullets}
    if not problems:
        return _check("length", "Length and readability", "pass", "Section and bullet lengths look easy to scan.",
                      1.0, **details)
    return _check("length", "Length and readability", "warning",
                  "Consider tightening: " + "; ".join(problems) + ".", 1.0, **details)


def _impact(facts: ResumeFacts) -> StructureCheck:
    bullets = facts.experience_bullets()
    if len(bullets) < 3:
        return _check("measurable_impact", "Measurable impact", "not_applicable",
                      "Too few experience bullets to assess.", 0.0, bullets=len(bullets))
    with_numbers = sum(1 for line in bullets if facts.has_number(line))
    share = with_numbers / len(bullets)
    details = {"bullets": len(bullets), "with_numbers": with_numbers}
    if share >= MIN_IMPACT_SHARE:
        return _check("measurable_impact", "Measurable impact", "pass",
                      f"{with_numbers} of {len(bullets)} experience bullets include figures.", 1.0, **details)
    return _check("measurable_impact", "Measurable impact", "warning",
                  f"Only {with_numbers} of {len(bullets)} experience bullets include figures. Where you have real "
                  "numbers (scale, time saved, results), adding them makes impact clearer. Do not estimate figures "
                  "you cannot support.", 1.0, **details)


def _parsing(facts: ResumeFacts) -> StructureCheck:
    issues: list[str] = []
    garbled = len(_GARBLED.findall(facts.text))
    if garbled:
        issues.append(f"{garbled} unreadable character(s) (symbol fonts or icons)")
    pages = facts.page_count
    if pages and len(facts.text) / pages < MIN_CHARS_PER_PAGE:
        issues.append("little text per page, so some content may be in images or graphics that cannot be read")
    if not facts.headed_sections:
        issues.append("no recognisable section headings")
    if facts.extraction_needs_review:
        issues.append("the AI extraction of this resume was flagged for review")
    details = {"garbled_characters": garbled, "pages": pages, "structured_extraction": facts.has_extraction}
    if not issues:
        return _check("parsing_quality", "Text extraction quality", "pass",
                      "The text was extracted cleanly.", 2.0, **details)
    status: CheckStatus = "fail" if garbled > 20 or len(issues) >= 3 else "warning"
    return _check("parsing_quality", "Text extraction quality", status,
                  "Possible parsing problems: " + "; ".join(issues) + ".", 2.0, **details)


def _repetition(facts: ResumeFacts) -> StructureCheck:
    words = [word for word in _WORD.findall(facts.text.casefold()) if word not in STOPWORDS]
    counts = Counter(words)
    repeated = sorted(
        word for word, count in counts.items()
        if count >= STUFFING_MIN_COUNT and words and count / len(words) >= STUFFING_SHARE
    )
    skill_items = 0
    if facts.data is not None:
        skill_items = sum(len(getattr(facts.data.skills, category)) for category in SKILL_CATEGORIES)
    details = {"repeated_terms": repeated[:10], "skill_items": skill_items}
    if not repeated and skill_items <= MAX_SKILL_ITEMS:
        return _check("keyword_repetition", "Keyword repetition", "pass",
                      "No signs of keyword stuffing were found.", 1.0, **details)
    parts = []
    if repeated:
        parts.append("very frequent terms: " + ", ".join(repeated[:5]))
    if skill_items > MAX_SKILL_ITEMS:
        parts.append(f"{skill_items} items in the skills section")
    return _check("keyword_repetition", "Keyword repetition", "warning",
                  "This may read as keyword stuffing (" + "; ".join(parts) + "). Repetition does not raise this "
                  "estimate; listing skills once and showing them in your experience does.", 1.0, **details)


def run_structure_checks(facts: ResumeFacts, today: date) -> list[StructureCheck]:
    return [
        _contact(facts),
        _headings(facts),
        *_presence(facts),
        _dates(facts, today),
        _empty_sections(facts),
        _length(facts),
        _impact(facts),
        _parsing(facts),
        _repetition(facts),
    ]
