"""Grounding checks for generated drafts: nothing unsupported about the candidate is presented as fact.

Each sentence (or interview answer point) is checked on its own and dropped when
it fails. The rules are deliberately strict; a dropped sentence is reported in
the document's validation summary, never shown as a fact.

For every sentence:
- Placeholders: only [CANDIDATE_NAME] / [NAME], [RECIPIENT] and input markers
  such as [number] are allowed. A contact placeholder ([EMAIL], [PHONE], [LINK],
  [HANDLE]) or an unknown one drops the sentence.
- Proper names: every capitalised word that does not start the sentence must
  appear in the sources, or in a short list of ordinary words. For a claim the
  sources are the facts and the target job title and company; for other
  sentences the job description counts too. An invented employer, school,
  product or certification is therefore rejected, and a claim cannot borrow a
  name from the job description.
- Skills: a recognised skill must be shown by the facts; in a motivation
  sentence it may instead come from the job description, but only as interest,
  never as experience.
- First-person experience ("I built", "I have 5 years", "my experience") must
  cite at least one existing fact.

For claims (statements about the candidate):
- at least one cited fact id, and every cited id must exist;
- no skill or job term (from the job description) that the facts do not show;
- every number must appear in the cited facts;
- "N years" may not exceed the dated experience in the profile.

For motivation sentences, numbers must appear in the job description.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from app.ats.schemas import JDRequirements
from app.copilot.facts import CandidateFacts
from app.job_discovery.skills import find_skills
from app.services.resume_grounding import SourceText

CANDIDATE_PLACEHOLDER = "[CANDIDATE_NAME]"
RECIPIENT_PLACEHOLDER = "[RECIPIENT]"
_PLACEHOLDER = re.compile(r"\[([A-Za-z][A-Za-z _-]{0,30})\]")
_INPUT_MARKERS = frozenset({"number", "percentage", "metric", "amount", "date", "team size", "duration"})
_CONTACT_MARKERS = frozenset({"EMAIL", "PHONE", "LINK", "HANDLE", "URL", "ADDRESS"})
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_YEARS = re.compile(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:full\s+|professional\s+)?(?:years?|yrs?)\b", re.I)
_WORD = re.compile(r"[^\W\d_][\w'’&+#.-]*")
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|[\"“(]\s*)$")
_FIRST_PERSON_EXPERIENCE = re.compile(
    # Past tense and experience words after "I"/"my" anywhere in the sentence ...
    r"\b(?:i|i've|i’ve|i'm|i’m|my|me)\b[^.?!]*\b(?:experience[ds]?|expertise|expert|proficien\w*|skilled|"
    r"built|led|developed|delivered|designed|implemented|managed|worked|used|shipped|created|migrated|launched|"
    r"owned|scaled|reduced|improved|increased|trained|deployed|years?|background|track record|familiar)\b"
    # ... or a present-tense work verb directly after "I" ("I build", not "I would love to build").
    r"|\bi\s+(?:currently\s+|also\s+|now\s+)?(?:build|lead|develop|use|work|design|manage|speciali[sz]e|own|"
    r"run|deliver|maintain)\b",
    re.I,
)
# Advice that coaches the candidate to claim experience ("say you have used X"); "say you have not" is fine.
_COACHED_CLAIM = re.compile(
    r"\b(?:say|claim|mention|tell\s+them|state|explain)\s+(?:that\s+)?you(?:'ve|’ve)?\s+"
    r"(?!(?:have\s+)?(?:not|never)\b|haven't|haven’t|didn't|didn’t|did\s+not)"
    r"(?:have|has|had|used|worked|built|led|know|are|were|did|managed|developed|shipped)\b",
    re.I,
)
# Capitalised words that are ordinary in letters and messages.
COMMON_WORDS = frozenset(
    """
    i dear hello hi hey thank thanks best kind warm regards sincerely yours cheers team hiring manager recruiter
    january february march april may june july august september october november december
    monday tuesday wednesday thursday friday saturday sunday english linkedin
    please looking i'd i'll i'm i've i’m i’ve i’d i’ll
    """.split()
)


@dataclass
class ValidationContext:
    facts: CandidateFacts
    jd_text: str
    jd: JDRequirements
    job_title: str | None = None
    company_name: str | None = None
    fact_source: SourceText = field(init=False)
    jd_source: SourceText = field(init=False)
    known_words: set[str] = field(init=False)
    claim_words: set[str] = field(init=False)
    missing_job_terms: list[str] = field(init=False)
    candidate_skills: set[str] = field(init=False)
    jd_skills: set[str] = field(init=False)

    def __post_init__(self) -> None:
        self.fact_source = SourceText(self.facts.all_text)
        self.jd_source = SourceText(self.jd_text)
        target = " ".join([self.job_title or "", self.company_name or ""])
        self.claim_words = _words(" ".join([self.facts.all_text, target]))
        self.known_words = self.claim_words | _words(self.jd_text)
        self.candidate_skills = self.facts.skills
        self.jd_skills = set(find_skills(self.jd_text)) | set(self.jd.technical_keywords)
        # Job terms the facts do not contain: a claim may not mention them (e.g. "experience with HIPAA").
        self.missing_job_terms = [
            term for term in [*self.jd.technical_keywords, *(item.term for item in self.jd.domain_terms)]
            if not self.fact_source.contains(term)
        ]

    @property
    def max_years(self) -> int | None:
        return math.floor(self.facts.total_years) if self.facts.total_years is not None else None


@dataclass
class Checked:
    """A sentence or answer point that passed, with the text normalised for rendering."""

    text: str
    fact_ids: list[str]
    flags: list[str]


@dataclass
class Tally:
    accepted: int = 0
    rejected: int = 0
    reasons: Counter[str] = field(default_factory=Counter)
    needs_input: bool = False

    def reject(self, reason: str) -> None:
        self.rejected += 1
        self.reasons[reason] += 1

    def as_dict(self) -> dict[str, object]:
        return {"accepted": self.accepted, "rejected": self.rejected, "reasons": dict(self.reasons),
                "needs_input": self.needs_input}

    def summary(self) -> str:
        reasons = ", ".join(f"{name} ({count})" for name, count in self.reasons.most_common())
        return f"{self.rejected} of {self.accepted + self.rejected} items were rejected: {reasons}"


def _norm_word(word: str) -> str:
    return word.strip(".-'’").casefold()


def _words(text: str) -> set[str]:
    return {_norm_word(word) for word in _WORD.findall(text)}


def _placeholders(text: str) -> tuple[str, list[str], str | None]:
    """(text with [NAME] normalised, flags, rejection reason)."""
    flags: list[str] = []
    for match in _PLACEHOLDER.finditer(text):
        token = match.group(1).strip()
        if token.upper() in ("NAME", "CANDIDATE_NAME", "CANDIDATE NAME", "RECIPIENT"):
            continue
        if token.upper() in _CONTACT_MARKERS:
            return text, flags, "contact_detail"
        if token.lower() in _INPUT_MARKERS:
            if "needs_input" not in flags:
                flags.append("needs_input")
            continue
        return text, flags, "unknown_placeholder"
    text = re.sub(r"\[(?:NAME|CANDIDATE[_ ]NAME)\]", CANDIDATE_PLACEHOLDER, text, flags=re.I)
    text = re.sub(r"\[RECIPIENT\]", RECIPIENT_PLACEHOLDER, text, flags=re.I)
    return text, flags, None


def _unknown_name(text: str, known_words: set[str]) -> bool:
    plain = _PLACEHOLDER.sub(" ", text)
    for match in _WORD.finditer(plain):
        word = match.group(0)
        if not word[0].isupper():
            continue
        if _SENTENCE_START.search(plain[: match.start()]):
            continue  # an ordinary capitalised first word
        normalised = _norm_word(word)
        if normalised in COMMON_WORDS or normalised in known_words:
            continue
        # Hyphenated or dotted names ("Node.js", "Scikit-learn") may be written differently in the sources.
        if all(part in known_words or not part for part in re.split(r"[-.]", normalised)):
            continue
        return True
    return False


def check_text(text: str, fact_ids: list[str], kind: str, context: ValidationContext) -> tuple[Checked | None, str | None]:
    """Check one sentence.

    ``kind`` is "claim" (about the candidate), "motivation" (interest, questions, closing lines) or "advice"
    (interview advice about a requirement the facts do not show: it may never coach a claim).
    """
    text = " ".join(text.split())
    if not text:
        return None, "empty"
    if len(text) > 500:
        return None, "too_long"
    text, flags, reason = _placeholders(text)
    if reason:
        return None, reason

    known_ids = [fact_id for fact_id in dict.fromkeys(fact_ids) if context.facts.get(fact_id) is not None]
    if len(known_ids) != len(set(fact_ids)):
        return None, "unknown_fact"
    plain = _PLACEHOLDER.sub(" ", text)
    if kind == "advice":
        if _COACHED_CLAIM.search(plain) or _YEARS.search(plain):
            return None, "coached_claim"
        kind = "motivation"
    first_person_experience = bool(_FIRST_PERSON_EXPERIENCE.search(plain))
    if kind == "claim" or first_person_experience:
        kind = "claim"
        if not known_ids:
            return None, "uncited_claim"

    if _unknown_name(text, context.claim_words if kind == "claim" else context.known_words):
        return None, "unsupported_name"
    if kind == "claim" and any(
        re.search(rf"(?<![\w]){re.escape(term)}(?![\w])", plain, re.I) for term in context.missing_job_terms
    ):
        return None, "unsupported_skill"

    skills = set(find_skills(plain))
    if kind == "claim":
        if skills - context.candidate_skills:
            return None, "unsupported_skill"
    elif skills - context.candidate_skills - context.jd_skills:
        return None, "unsupported_skill"

    if kind == "claim":
        for match in _YEARS.finditer(plain):
            if context.max_years is None or float(match.group(1)) > context.max_years:
                return None, "overstated_years"
        plain = _YEARS.sub(" ", plain)  # checked above, not against the cited facts' numbers

    numbers = {value.replace(",", "") for value in _NUMBER.findall(plain)}
    if numbers:
        if kind == "claim":
            cited = SourceText(context.facts.texts(known_ids))
            if not numbers <= cited.numbers:
                return None, "unsupported_number"
        elif not numbers <= context.jd_source.numbers:
            return None, "unsupported_number"
    return Checked(text, known_ids, flags), None


def requirement_in_job(requirement: str | None, context: ValidationContext) -> str | None:
    """The requirement if the job description states it (copied or closely paraphrased), else None."""
    if not requirement:
        return None
    requirement = " ".join(requirement.split())
    if context.jd_source.contains(requirement) or context.jd_source.text_supported(requirement):
        return requirement
    return None
