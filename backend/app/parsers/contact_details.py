"""Deterministic detection and redaction of contact details.

Email addresses, phone numbers, and URLs are found with patterns instead of an
LLM, which means:

* they are never hallucinated: every value is copied from the document, and
* they are replaced by placeholders before text is sent to an LLM provider, so
  the provider never receives them (data minimisation).
"""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email

from app.schemas.resume_extraction import normalize_url

EMAIL_PLACEHOLDER = "[EMAIL]"
PHONE_PLACEHOLDER = "[PHONE]"
LINK_PLACEHOLDER = "[LINK]"

_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}(?![\w-])")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"'|]+")
# Profile links are often written without a scheme ("linkedin.com/in/ada").
_BARE_PROFILE_URL = re.compile(r"(?i)(?<![\w./@-])(?:[a-z]{2,3}\.)?(?:linkedin\.com|github\.com)/[^\s<>\"'|,;]+")
# Phone candidates: optional country code, then digits with common separators.
_PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{1,5}\)[\s.-]?)?\d[\d\s.\-/]{6,18}\d(?!\w)")
_YEAR = re.compile(r"(19|20)\d{2}")
_PORTFOLIO_LABEL = re.compile(r"(?i)\b(portfolio|website|personal site|blog|homepage)\b")
_PORTFOLIO_HOSTS = (".github.io", ".vercel.app", ".netlify.app", ".pages.dev", ".notion.site", ".carrd.co")
_NOT_PORTFOLIO_HOSTS = ("linkedin.com", "github.com", "credly.com", "coursera.org", "udemy.com", "google.com")
_TRAILING_PUNCTUATION = ".,;:)]}>'\""


@dataclass(frozen=True, slots=True)
class ContactDetails:
    email: str | None = None
    phone: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    urls: list[str] = field(default_factory=list)


def _host(url: str) -> str:
    return (urlsplit(url if "://" in url else f"https://{url}").hostname or "").lower()


def _host_is(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def _trim_url(url: str) -> str:
    return url.rstrip(_TRAILING_PUNCTUATION)


def _valid_email(candidate: str) -> str | None:
    try:
        return validate_email(candidate, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None


def _phone_candidates(text: str) -> list[str]:
    found: list[str] = []
    for match in _PHONE.finditer(text):
        raw = match.group(0).strip()
        digits = re.sub(r"\D", "", raw)
        if not 10 <= len(digits) <= 15:
            continue
        groups = re.findall(r"\d+", raw)
        # Date ranges such as "2019 - 2021 2022" are not phone numbers.
        if all(len(group) == 4 and _YEAR.fullmatch(group) for group in groups):
            continue
        if re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", raw):
            continue
        found.append(raw)
    return found


def _url_candidates(text: str, links: list[str]) -> list[str]:
    urls: list[str] = []
    for match in [*_URL.findall(text), *_BARE_PROFILE_URL.findall(text), *links]:
        candidate = _trim_url(match)
        if candidate.lower().startswith("mailto:"):
            continue
        try:
            normalized = normalize_url(candidate)
        except ValueError:
            continue
        if normalized not in urls:
            urls.append(normalized)
    return urls


def _pick_portfolio(text: str, urls: list[str]) -> str | None:
    candidates = [url for url in urls if not any(_host_is(_host(url), d) for d in _NOT_PORTFOLIO_HOSTS)]
    if not candidates:
        return None
    # 1. A URL on a line labelled "Portfolio", "Website", ...
    for line in text.splitlines():
        if _PORTFOLIO_LABEL.search(line):
            for url in candidates:
                bare = url.split("://", 1)[1].rstrip("/").lower()
                if bare in line.lower() or bare.removeprefix("www.") in line.lower():
                    return url
    # 2. A typical personal-site host.
    for url in candidates:
        if _host(url).endswith(_PORTFOLIO_HOSTS):
            return url
    # 3. A URL in the contact block at the top of the resume.
    head = "\n".join(text.splitlines()[:12]).lower()
    for url in candidates:
        bare = url.split("://", 1)[1].rstrip("/").lower()
        if bare.removeprefix("www.") in head:
            return url
    return None


def find_contact_details(text: str, links: list[str] | None = None) -> ContactDetails:
    """Return the first email, phone, and profile URLs that appear in ``text``/``links``."""
    links = links or []
    email = None
    mailto = [link[7:].split("?", 1)[0] for link in links if link.lower().startswith("mailto:")]
    for candidate in [*_EMAIL.findall(text), *mailto]:
        email = _valid_email(candidate)
        if email:
            break

    phones = _phone_candidates(text)
    urls = _url_candidates(text, links)
    linkedin = next((u for u in urls if _host_is(_host(u), "linkedin.com")), None)
    github = next((u for u in urls if _host_is(_host(u), "github.com")), None)
    return ContactDetails(
        email=email,
        phone=phones[0] if phones else None,
        linkedin_url=linkedin,
        github_url=github,
        portfolio_url=_pick_portfolio(text, urls),
        urls=urls,
    )


def redact_contact_details(text: str) -> str:
    """Replace emails, phone numbers, and URLs with neutral placeholders."""
    redacted = _EMAIL.sub(EMAIL_PLACEHOLDER, text)
    redacted = _URL.sub(LINK_PLACEHOLDER, redacted)
    redacted = _BARE_PROFILE_URL.sub(LINK_PLACEHOLDER, redacted)
    for phone in sorted(set(_phone_candidates(redacted)), key=len, reverse=True):
        redacted = redacted.replace(phone, PHONE_PLACEHOLDER)
    return redacted
