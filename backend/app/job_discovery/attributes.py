"""Deterministic attribute extraction: employment and workplace type, experience, salary, country.

Each function returns ``None`` when the text does not state the value. Nothing
is guessed from seniority words, company names, or typical market values.
"""

import re
from dataclasses import dataclass

from app.models.job import EmploymentType, SalaryInterval, WorkplaceType

# ------------------------------------------------------------------ employment type
_EMPLOYMENT_PATTERNS: tuple[tuple[re.Pattern[str], EmploymentType], ...] = (
    (re.compile(r"\bintern(ship)?s?\b|\bwerkstudent", re.I), EmploymentType.INTERNSHIP),
    (re.compile(r"\bpart[\s_-]?time\b|\bteilzeit\b", re.I), EmploymentType.PART_TIME),
    (re.compile(r"\b(temporary|temp|fixed[\s-]term|seasonal)\b", re.I), EmploymentType.TEMPORARY),
    (re.compile(r"\b(contract(or)?|freelance|freelancer|consultant\s+contract)\b", re.I), EmploymentType.CONTRACT),
    (re.compile(r"\bfull[\s_-]?time\b|\bvollzeit\b", re.I), EmploymentType.FULL_TIME),
)


def employment_from_source(raw: str | None) -> EmploymentType | None:
    """Map provider wording ("Full-time", "full_time", "Intern") to the enum."""
    if not raw:
        return None
    for pattern, value in _EMPLOYMENT_PATTERNS:
        if pattern.search(raw):
            return value
    return None


_TITLE_EMPLOYMENT: tuple[tuple[re.Pattern[str], EmploymentType], ...] = (
    (re.compile(r"\bintern(ship)?\b", re.I), EmploymentType.INTERNSHIP),
    (re.compile(r"\bpart[\s-]?time\b", re.I), EmploymentType.PART_TIME),
    (re.compile(r"\(\s*contract\s*\)|\bcontract\s*(role|position)\b|[-–|]\s*contract\s*$", re.I),
     EmploymentType.CONTRACT),
    (re.compile(r"\b(temporary|fixed[\s-]term)\b", re.I), EmploymentType.TEMPORARY),
    (re.compile(r"\bfull[\s-]?time\b", re.I), EmploymentType.FULL_TIME),
)


def employment_from_title(title: str) -> EmploymentType | None:
    for pattern, value in _TITLE_EMPLOYMENT:
        if pattern.search(title):
            return value
    return None


# ------------------------------------------------------------------ workplace type
def workplace_from_source(raw: str | None) -> WorkplaceType | None:
    """Lever ``workplaceType``: "on-site", "remote", "hybrid", "unspecified"."""
    if not raw:
        return None
    value = raw.strip().lower().replace("_", "-")
    if value in {"remote", "fully-remote"}:
        return WorkplaceType.REMOTE
    if value == "hybrid":
        return WorkplaceType.HYBRID
    if value in {"on-site", "onsite", "on site", "in-office", "office"}:
        return WorkplaceType.ONSITE
    return None


_REMOTE_LABEL = re.compile(r"\b(remote|anywhere|work from home|wfh|home[\s-]based|telecommute)\b", re.I)
_HYBRID_LABEL = re.compile(r"\bhybrid\b", re.I)
_ONSITE_LABEL = re.compile(r"\b(on[\s-]?site|in[\s-]office|office[\s-]based)\b", re.I)
_REMOTE_PHRASE = re.compile(
    r"\b(fully remote|100% remote|remote[\s-]first|remote position|remote role|this role is remote|"
    r"work(ing)? remotely from anywhere|position is remote|role is fully remote)\b",
    re.I,
)
_HYBRID_PHRASE = re.compile(r"\b(hybrid (role|position|working|work model|schedule)|this role is hybrid)\b", re.I)
_ONSITE_PHRASE = re.compile(
    r"\b(this (role|position) is (fully )?(on[\s-]?site|in[\s-]office)|must work on[\s-]?site|"
    r"fully on[\s-]?site|on[\s-]?site (role|position))\b",
    re.I,
)


def workplace_from_label(*labels: str | None) -> WorkplaceType | None:
    """Location or title labels such as "Remote - US" or "London (Hybrid)"."""
    text = " ".join(label for label in labels if label)
    if not text:
        return None
    if _HYBRID_LABEL.search(text):
        return WorkplaceType.HYBRID
    if _REMOTE_LABEL.search(text):
        return WorkplaceType.REMOTE
    if _ONSITE_LABEL.search(text):
        return WorkplaceType.ONSITE
    return None


def workplace_from_description(text: str) -> WorkplaceType | None:
    """Only explicit statements count; a single mention of "remote" is not enough."""
    found = {
        WorkplaceType.HYBRID: bool(_HYBRID_PHRASE.search(text)),
        WorkplaceType.REMOTE: bool(_REMOTE_PHRASE.search(text)),
        WorkplaceType.ONSITE: bool(_ONSITE_PHRASE.search(text)),
    }
    hits = [kind for kind, present in found.items() if present]
    return hits[0] if len(hits) == 1 else None  # conflicting statements: unknown


# ------------------------------------------------------------------ experience
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_YEARS = r"(?:years?|yrs?)"
_RANGE = re.compile(rf"\b{_NUM}\s*\+?\s*(?:-|–|—|to)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I)
_PLUS = re.compile(rf"\b{_NUM}\s*(?:\+|plus)\s*{_YEARS}|\b{_NUM}\s*{_YEARS}\s*\+|\b{_NUM}\s*or more\s*{_YEARS}", re.I)
_AT_LEAST = re.compile(rf"\b(?:at least|minimum(?: of)?|min\.?|over|more than)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I)
_PLAIN = re.compile(rf"\b{_NUM}\s*{_YEARS}", re.I)
_EXPERIENCE_WORD = re.compile(r"\bexp(erience|\.)?\b|\bbackground\b|\bworking (in|with|as)\b", re.I)
PREFERRED_MARKER = re.compile(
    r"\b(nice[\s-]to[\s-]have|(is|are|would be) a (big |huge )?plus|a plus\b|bonus( points)?|preferred|"
    r"desirable|ideally|would be great|advantageous|is an advantage|good to have)\b",
    re.I,
)
MAX_YEARS = 40
# "4+ years of Python; 7+ years is a plus" holds two separate statements.
_CLAUSE_SPLIT = re.compile(r";|(?<=[a-z)])\.\s+|\s+[–—]\s+")


def _number(value: str) -> int | None:
    value = value.lower()
    number = _NUMBER_WORDS.get(value) if not value.isdigit() else int(value)
    return number if number is not None and 0 <= number <= MAX_YEARS else None


def _near_experience(line: str, start: int, end: int) -> bool:
    return bool(_EXPERIENCE_WORD.search(line[max(0, start - 50): end + 80]))


@dataclass(frozen=True)
class ExperienceRange:
    minimum: int | None
    maximum: int | None


def extract_experience(lines: list[str]) -> ExperienceRange | None:
    """Years of experience stated in requirement lines ("3-5 years", "5+ years of ...").

    Lines marked as optional ("... is a plus") are ignored. The strictest stated
    minimum is used; a maximum is kept only when it is consistent with it.
    """
    minimums: list[int] = []
    maximums: list[int] = []
    clauses = [clause for line in lines for clause in _CLAUSE_SPLIT.split(line) if clause.strip()]
    for line in clauses:
        if PREFERRED_MARKER.search(line):
            continue
        consumed: list[tuple[int, int]] = []

        def free(start: int, end: int, taken: list[tuple[int, int]] = consumed) -> bool:
            return all(end <= a or start >= b for a, b in taken)

        for match in _RANGE.finditer(line):
            low, high = _number(match.group(1)), _number(match.group(2))
            if low is not None and high is not None and low <= high and _near_experience(line, *match.span()):
                minimums.append(low)
                maximums.append(high)
                consumed.append(match.span())
        for pattern in (_PLUS, _AT_LEAST, _PLAIN):
            for match in pattern.finditer(line):
                if not free(*match.span()) or not _near_experience(line, *match.span()):
                    continue
                value = next((group for group in match.groups() if group), None)
                number = _number(value) if value else None
                if number is not None and number > 0:
                    minimums.append(number)
                    consumed.append(match.span())
    if not minimums:
        return None
    minimum = max(minimums)
    maximum = max(maximums) if maximums else None
    if maximum is not None and maximum < minimum:
        maximum = None
    return ExperienceRange(minimum, maximum)


# ------------------------------------------------------------------ salary
_CURRENCY_CODES = (
    "USD", "GBP", "EUR", "INR", "CAD", "AUD", "NZD", "SGD", "CHF", "JPY", "CNY", "UAH", "PLN",
    "SEK", "NOK", "DKK", "BRL", "MXN", "ZAR", "AED", "HKD", "ILS", "CZK", "HUF", "RON",
)
_DOLLAR_COUNTRY = {"CA": "CAD", "AU": "AUD", "NZ": "NZD", "SG": "SGD", "HK": "HKD", "MX": "MXN"}
_SYMBOLS = {"£": "GBP", "€": "EUR", "₹": "INR", "₴": "UAH", "zł": "PLN", "R$": "BRL"}
_CUR = r"(?P<cur{n}>R\$|US\$|C\$|A\$|\$|£|€|₹|₴|zł|Rs\.?|" + "|".join(_CURRENCY_CODES) + r")"
_AMOUNT = (
    # Indian lakh grouping (12,00,000), thousands separators, or plain numbers.
    r"(?P<num{n}>\d{{1,2}}(?:,\d{{2}})+,\d{{3}}|\d{{1,3}}(?:[,\s.]\d{{3}})+(?:\.\d{{1,2}})?|\d+(?:\.\d{{1,2}})?)"
    r"(?![\d,.]?\d)\s*(?P<k{n}>[kK]\b)?"
    # "$50M", "$2 billion": company figures, not pay.
    r"(?!\s*(?:[mMbB]\b|mn\b|bn\b|million|billion))"
)
_SIDE = r"(?:" + _CUR + r"\s?)?" + _AMOUNT + r"(?:\s?" + _CUR.replace("{n}", "{n}b") + r")?"
_SALARY_RANGE = re.compile(
    _SIDE.format(n=1).replace("{n}", "1")
    + r"\s*(?:-|–|—|to|and)\s*"
    + _SIDE.format(n=2).replace("{n}", "2"),
    re.I,
)
_SALARY_SINGLE = re.compile(_SIDE.format(n=1).replace("{n}", "1"), re.I)
_SALARY_CONTEXT = re.compile(
    r"\b(salary|salaries|compensation|pay|paid|base|wage|ote|remuneration|stipend|rate|package|"
    r"per (hour|year|annum|month|day|week)|annual|hourly|k\b)",
    re.I,
)
_INTERVALS: tuple[tuple[re.Pattern[str], SalaryInterval], ...] = (
    (re.compile(r"per[\s-]?hour|/\s?h(ou)?r\b|hourly|an hour|p/h\b|\bph\b|wage", re.I), SalaryInterval.HOUR),
    (re.compile(r"per[\s-]?day|/\s?day\b|daily|a day\b|day rate", re.I), SalaryInterval.DAY),
    (re.compile(r"per[\s-]?week|/\s?w(ee)?k\b|weekly|a week\b", re.I), SalaryInterval.WEEK),
    (re.compile(r"per[\s-]?month|/\s?mo(nth)?\b|monthly|a month\b|p\.?m\.?\b", re.I), SalaryInterval.MONTH),
    (re.compile(r"per[\s-]?(year|annum)|/\s?y(ea)?r\b|annual|yearly|a year\b|p\.?a\.?\b|salary", re.I),
     SalaryInterval.YEAR),
)
MAX_SALARY = 10_000_000


@dataclass(frozen=True)
class SalaryRange:
    minimum: float | None
    maximum: float | None
    currency: str | None
    interval: SalaryInterval | None


def normalize_interval(raw: str | None) -> SalaryInterval | None:
    if not raw:
        return None
    if raw.strip().lower() in {member.value for member in SalaryInterval}:
        return SalaryInterval(raw.strip().lower())
    for pattern, interval in _INTERVALS:
        if pattern.search(raw.replace("-", " ")):
            return interval
    return None


def _currency(token: str | None, country: str | None) -> str | None:
    if not token:
        return None
    token = token.strip().rstrip(".")
    upper = token.upper()
    if upper in _CURRENCY_CODES:
        return upper
    if token in _SYMBOLS:
        return _SYMBOLS[token]
    if upper in {"RS"}:
        return "INR"
    if upper == "US$":
        return "USD"
    if upper == "C$":
        return "CAD"
    if upper == "A$":
        return "AUD"
    if token == "$":
        return _DOLLAR_COUNTRY.get(country or "", "USD")
    return None


def _amount(number: str, thousands: str | None) -> float | None:
    text = number.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", text):  # European thousands separators: 50.000
        text = text.replace(".", "")
    text = text.replace(",", "")
    try:
        value = float(text)
    except ValueError:
        return None
    if thousands:
        value *= 1000
    return value if 0 < value <= MAX_SALARY else None


def parse_salary_text(text: str, country: str | None = None, *, require_currency: bool = True) -> SalaryRange | None:
    """Parse "$120,000 - $150,000 a year", "£45k-£55k", "17,600 UAH". ``None`` if unclear."""
    if not text:
        return None
    interval = normalize_interval(text)
    match = _SALARY_RANGE.search(text)
    if match:
        currency = (
            _currency(match.group("cur1") or match.group("cur1b"), country)
            or _currency(match.group("cur2") or match.group("cur2b"), country)
        )
        k_suffix = match.group("k2")
        low = _amount(match.group("num1"), match.group("k1") or k_suffix)
        high = _amount(match.group("num2"), k_suffix)
        if currency is None and require_currency:
            return None
        if low is None or high is None or low > high:
            return None
        return SalaryRange(low, high, currency, interval)
    match = _SALARY_SINGLE.search(text)
    if not match:
        return None
    currency = _currency(match.group("cur1") or match.group("cur1b"), country)
    value = _amount(match.group("num1"), match.group("k1"))
    if value is None or (currency is None and require_currency):
        return None
    lowered = text.lower()
    if re.search(r"\bup to\b|\bmax(imum)?\b", lowered):
        return SalaryRange(None, value, currency, interval)
    if re.search(r"\bfrom\b|\bstarting at\b|\bmin(imum)?\b|\+", lowered):
        return SalaryRange(value, None, currency, interval)
    return SalaryRange(value, value, currency, interval)


def extract_salary_from_lines(lines: list[str], country: str | None) -> SalaryRange | None:
    """Salary stated in a description line that talks about pay and names a currency."""
    for line in lines:
        if not _SALARY_CONTEXT.search(line):
            continue
        if re.search(r"\b(revenue|raised|funding|valuation|customers|users|arr)\b", line, re.I):
            continue
        result = parse_salary_text(line, country)
        if result is not None and (result.minimum or 0) >= 10 and (result.maximum or result.minimum or 0) >= 10:
            return result
    return None


# ------------------------------------------------------------------ country
_COUNTRY_NAMES = {
    "united states": "US", "united states of america": "US", "usa": "US", "us": "US", "u.s.": "US",
    "united kingdom": "GB", "uk": "GB", "u.k.": "GB", "great britain": "GB", "england": "GB",
    "scotland": "GB", "wales": "GB", "northern ireland": "GB", "canada": "CA", "germany": "DE",
    "deutschland": "DE", "france": "FR", "spain": "ES", "italy": "IT", "netherlands": "NL",
    "the netherlands": "NL", "ireland": "IE", "india": "IN", "australia": "AU", "new zealand": "NZ",
    "singapore": "SG", "japan": "JP", "brazil": "BR", "mexico": "MX", "poland": "PL", "portugal": "PT",
    "sweden": "SE", "norway": "NO", "denmark": "DK", "finland": "FI", "switzerland": "CH",
    "austria": "AT", "belgium": "BE", "israel": "IL", "ukraine": "UA", "south africa": "ZA",
    "united arab emirates": "AE", "uae": "AE", "argentina": "AR", "colombia": "CO", "chile": "CL",
    "czech republic": "CZ", "czechia": "CZ", "romania": "RO", "hungary": "HU", "greece": "GR",
    "turkey": "TR", "philippines": "PH", "indonesia": "ID", "malaysia": "MY", "vietnam": "VN",
    "south korea": "KR", "korea": "KR", "china": "CN", "hong kong": "HK", "taiwan": "TW",
    "estonia": "EE", "lithuania": "LT", "latvia": "LV", "nigeria": "NG", "kenya": "KE", "egypt": "EG",
    "pakistan": "PK", "bangladesh": "BD", "sri lanka": "LK",
}
_US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
    "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)
_CA_PROVINCES = frozenset("AB BC MB NB NL NS NT NU ON PE QC SK YT".split())
_US_STATE_NAMES = frozenset(
    {"california", "new york", "texas", "washington", "massachusetts", "illinois", "colorado", "florida",
     "georgia", "oregon", "virginia", "north carolina", "pennsylvania", "new jersey", "arizona", "utah",
     "michigan", "minnesota", "ohio", "tennessee", "maryland", "wisconsin", "missouri", "indiana"}
)
_ISO_ALIASES = {"UK": "GB"}


def normalize_country_code(value: str | None) -> str | None:
    if not value:
        return None
    code = value.strip().upper()
    code = _ISO_ALIASES.get(code, code)
    return code if re.fullmatch(r"[A-Z]{2}", code) else None


def country_from_location(location: str | None) -> str | None:
    """Only when the location names a country, US state, or Canadian province explicitly."""
    if not location:
        return None
    countries: set[str] = set()
    for chunk in re.split(r"\s*[;|/]\s*|\s+or\s+", location):
        parts = [part.strip(" .()") for part in re.split(r",|\s+-\s+", chunk) if part.strip(" .()")]
        if not parts:
            continue
        last = parts[-1]
        code: str | None = _COUNTRY_NAMES.get(last.lower())
        if code is None and len(parts) >= 2 and last in _US_STATES:
            code = "US"
        elif code is None and len(parts) >= 2 and last in _CA_PROVINCES:
            code = "CA"
        elif code is None and last.lower() in _US_STATE_NAMES and len(parts) >= 2:
            code = "US"
        if code is None:
            # "Remote (US)", "Remote - UK"
            for part in parts:
                code = _COUNTRY_NAMES.get(part.lower())
                if code:
                    break
        if code:
            countries.add(code)
    return countries.pop() if len(countries) == 1 else None
