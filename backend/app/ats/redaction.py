"""Identity redaction for resume text sent to a language model.

Runs after ``redact_contact_details`` (emails, phones, URLs) and removes what
identifies the candidate beyond those:

1. **Name-derived handles**, in any case: two or more parts of the candidate's
   name joined by ``.``, ``_``, ``-`` or nothing ("priya.raman", "PRIYA_RAMAN",
   "priyaraman", "raman-priya"), an initial joined to a name part by a separator
   ("p.raman", "priya_r"), and a name part with a number ("priya97"), each with an
   optional trailing number. Replaced by ``[HANDLE]``.
2. **@handles** ("@priyaraman", "@code_wiz"). Common code annotations and
   decorators ("@Override", "@property") and npm scopes ("@angular/core") are
   kept unless they contain a name part.
3. **Labelled handles** ("GitHub: priyaraman", "Kaggle: pr_92 |"): a single
   handle-like token after a profile label, with nothing else after it.
4. **The name itself** (``replace_name``): the full name in any case (matched
   before the handle rules), then each part as written or in capitals.

Every rule is conservative: a bare lower-case name part ("will", "rose") and
ordinary words, skills and project names are left alone, because removing them
would change the meaning of the resume. Without a known name only rules 2 and 3
apply.
"""

import re

NAME_PLACEHOLDER = "[NAME]"
HANDLE_PLACEHOLDER = "[HANDLE]"

_SEPARATOR = "[._-]"
# Start and end of an identifier: not inside a longer word, email, URL path or @handle.
_START = r"(?<![\w@./-])"
_END = r"(?![\w-])"

# Code annotations and decorators that are written like @handles in technical resumes.
_CODE_ANNOTATIONS = frozenset(
    word.casefold()
    for word in """
    Override Deprecated FunctionalInterface SuppressWarnings SafeVarargs Component Service Repository Controller
    RestController Autowired Bean Configuration Entity Table Column Id Transactional Inject Injectable Test
    BeforeEach AfterEach SpringBootApplication RequestMapping GetMapping PostMapping Value Input Output NgModule
    Directive Pipe HostListener ViewChild Data Builder Slf4j Getter Setter
    property staticmethod classmethod dataclass abstractmethod cached_property lru_cache cache wraps override
    contextmanager jit njit tf function task shared_task app router fixture pytest media import apply tailwind
    keyframes font-face supports layer container tailwindcss
    """.split()
)
_AT_HANDLE = re.compile(r"(?<![\w@.])@([A-Za-z0-9_](?:[\w.-]{0,38}[A-Za-z0-9_])?)(?![\w-])")

_PROFILE_LABELS = (
    r"github|gitlab|bitbucket|twitter|x \(twitter\)|instagram|telegram|discord|slack|skype|kaggle|leetcode|"
    r"hackerrank|hacker rank|codeforces|codechef|topcoder|medium|dev\.to|stack ?overflow|reddit|mastodon|"
    r"threads|tiktok|youtube|behance|dribbble|linkedin|handle|username|user name|user ?id"
)
# "Label: value" where value is one token followed by the end of the line or a list separator.
_LABELLED_HANDLE = re.compile(
    rf"(?im)\b(?P<label>{_PROFILE_LABELS})(?P<sep>\s*:\s*)(?P<value>@?[A-Za-z0-9][\w.-]{{0,38}}[A-Za-z0-9_])"
    r"(?=[ \t]*(?:$|[|,;•·/)]))"
)
_PLAIN_CAPITALISED = re.compile(r"[A-Z][a-z]+")


def name_parts(name: str | None) -> list[str]:
    """Parts of the name usable for matching (two or more letters), longest first."""
    if not name:
        return []
    parts = {part.strip(".,'’") for part in re.split(r"[\s-]+", name)}
    return sorted((part for part in parts if len(part) >= 2 and part.isalpha()), key=len, reverse=True)


def _initials(name: str | None) -> list[str]:
    if not name:
        return []
    return sorted({part[0] for part in re.split(r"[\s-]+", name) if part and part[0].isalpha()})


def _contains_name_part(token: str, parts: list[str]) -> bool:
    folded = token.casefold()
    return any(len(part) >= 3 and part.casefold() in folded for part in parts)


def _handle_pattern(name: str | None) -> re.Pattern[str] | None:
    parts = name_parts(name)
    if not parts:
        return None
    full = "|".join(re.escape(part) for part in parts)
    initials = "".join(re.escape(initial) for initial in _initials(name))
    number = rf"(?:{_SEPARATOR}?\d+)?"
    forms = [
        rf"(?:{full})(?:{_SEPARATOR}?(?:{full}))+{number}",  # priya.raman, priyaraman, raman_priya2
        rf"(?:{full}){_SEPARATOR}?\d{{2,}}",  # priya97, priya_2024
    ]
    if initials:
        forms += [
            rf"[{initials}]{_SEPARATOR}(?:{full}){number}",  # p.raman
            rf"(?:{full}){_SEPARATOR}[{initials}]{number}",  # priya_r
        ]
    return re.compile(rf"{_START}(?:{'|'.join(forms)}){_END}", re.I)


def redact_handles(text: str, name: str | None = None) -> str:
    """Replace usernames and handles (rules 1-3 of the module docstring) with ``[HANDLE]``."""
    parts = name_parts(name)

    def at_handle(match: re.Match[str]) -> str:
        handle = match.group(1)
        rest = text[match.end():match.end() + 1]
        if _contains_name_part(handle, parts):
            return HANDLE_PLACEHOLDER
        if rest in ("/", "(") or "." in handle or handle.casefold() in _CODE_ANNOTATIONS:
            return match.group(0)  # npm scope, call, decorator path or annotation
        return HANDLE_PLACEHOLDER

    text = _AT_HANDLE.sub(at_handle, text)

    def labelled(match: re.Match[str]) -> str:
        value = match.group("value")
        # "Kaggle: Grandmaster" is an achievement, not a handle.
        if _PLAIN_CAPITALISED.fullmatch(value) and not _contains_name_part(value, parts):
            return match.group(0)
        return f"{match.group('label')}{match.group('sep')}{HANDLE_PLACEHOLDER}"

    text = _LABELLED_HANDLE.sub(labelled, text)
    pattern = _handle_pattern(name)
    if pattern is None:
        return text
    # A hyphenated part of the name as the person writes it ("Anne-Marie") is the name, not a handle.
    hyphenated = {part.casefold() for part in (name or "").split() if "-" in part}
    return pattern.sub(
        lambda m: NAME_PLACEHOLDER if m.group(0).casefold() in hyphenated else HANDLE_PLACEHOLDER, text
    )


def replace_name(text: str, name: str | None) -> str:
    """Replace the candidate's name with [NAME]: the full name in any case, then each part of it.

    Parts are matched as whole words as written or in capitals ("Priya", "PRIYA"), not in lower case, so a
    name that is also a common word ("Will", "Rose") does not erase ordinary text.
    """
    if not name or not name.strip():
        return text
    text = _replace_full_name(text, name)
    for part in sorted({part.strip(".,") for part in name.split()}, key=len, reverse=True):
        if len(part) < 2:
            continue
        forms = "|".join(re.escape(form) for form in dict.fromkeys([part, part.upper(), part.capitalize()]))
        text = re.sub(rf"(?<!\w)(?:{forms})(?:'s|’s)?(?!\w)", NAME_PLACEHOLDER, text)
    return text


def _replace_full_name(text: str, name: str) -> str:
    full = r"\s+".join(re.escape(part) for part in name.split())
    return re.sub(rf"(?<!\w){full}(?!\w)", NAME_PLACEHOLDER, text, flags=re.I)


def redact_identity(text: str, name: str | None) -> str:
    """The full name, then handles (so "priya.raman" becomes one [HANDLE], not "[NAME].[NAME]"), then name parts."""
    if name and name.strip():
        text = _replace_full_name(text, name)
    return replace_name(redact_handles(text, name), name)
