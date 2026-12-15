"""The ATS compatibility estimate: transparent, configurable, deterministic.

    overall = w_keywords   * required keyword coverage
            + w_skills     * technical skill alignment
            + w_experience * experience alignment
            + w_relevance  * project and responsibility relevance
            + w_structure  * resume structure and readability

Each component is 0-100. Default weights are 30/25/20/15/10 and must add up to 1.

Rules that keep the estimate honest:

* Each keyword counts once, whatever its frequency, so repetition (keyword
  stuffing) never adds points, and skills the job does not ask for add nothing.
* Equivalent spellings are one keyword ("K8s" = Kubernetes): an exact match and
  a recognised synonym both earn full credit, a contextual match (all words of a
  multi-word term in one resume line, not as the phrase) earns half.
* A skill that appears only in a skills list earns less skill-alignment credit
  than one shown in experience, projects or certifications.
* Skills offered as alternatives ("Snowflake or BigQuery") are one
  requirement, met by whichever of them the resume shows best.
* Years of experience count only when at least one role relates to the job
  (shared skills or title words); otherwise they are treated as not assessable.
* Missing resume content scores 0. A component the job description gives no
  basis for is "unknown" and counts as the lower of the configured neutral value
  (50) and the required-keyword coverage, so gaps in the job description can
  never lift a resume above what its keywords show.

The result is an independent estimate of how well the resume text covers the
job description. It is not the score of any employer's applicant tracking
system and does not predict hiring outcomes. No language model is used here.
"""

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Literal

from app.ats.jd_analysis import EDUCATION_PATTERNS
from app.ats.resume_facts import DEMONSTRATED_SECTIONS, ResumeFacts
from app.ats.schemas import JDRequirements
from app.ats.structure import StructureCheck, structure_score
from app.ats.text import WORD_PATTERN, content_tokens, key, normalize_space, stem
from app.core.config import Settings
from app.job_discovery.skills import find_skills, surface_forms
from app.matching.experience import candidate_experience, experience_fit
from app.matching.scoring import JobRequirements, label_for, relevant_roles

ATS_SCORING_VERSION = "2"  # 2: either/or skill groups; unrelated experience is not counted
COMPONENTS: tuple[str, ...] = ("keywords", "skills", "experience", "relevance", "structure")
REQUIRED_SHARE = 0.8
MATCH_CREDIT = {"exact": 1.0, "synonym": 1.0, "contextual": 0.5, "missing": 0.0}
SKILL_CREDIT = {"demonstrated": 1.0, "listed": 0.75, "summary_only": 0.5, "missing": 0.0}
COVERED_OVERLAP = 0.5
PARTIAL_OVERLAP = 0.25
MAX_RESPONSIBILITIES = 15
YEARS_SHARE = 0.75  # of the experience component when the job states both years and education
EDUCATION_RANK = {"diploma": 1, "associate": 2, "bachelor": 3, "degree": 3, "master": 4, "doctorate": 5}

MatchType = Literal["exact", "synonym", "contextual", "missing"]
KeywordImportance = Literal["required", "preferred", "mentioned"]


class WeightError(ValueError):
    pass


@dataclass(frozen=True)
class AtsConfig:
    weight_keywords: float = 0.30
    weight_skills: float = 0.25
    weight_experience: float = 0.20
    weight_relevance: float = 0.15
    weight_structure: float = 0.10
    unknown_score: float = 50.0

    def __post_init__(self) -> None:
        weights = self.weights()
        if any(value < 0 or value > 1 for value in weights.values()):
            raise WeightError("Every ATS weight must be between 0 and 1.")
        if abs(sum(weights.values()) - 1.0) > 1e-6:
            raise WeightError("The ATS weights must add up to 1.")
        if not 0 <= self.unknown_score <= 100:
            raise WeightError("The unknown component score must be between 0 and 100.")

    @classmethod
    def from_settings(cls, settings: Settings) -> "AtsConfig":
        return cls(
            weight_keywords=settings.ats_weight_keywords,
            weight_skills=settings.ats_weight_skills,
            weight_experience=settings.ats_weight_experience,
            weight_relevance=settings.ats_weight_relevance,
            weight_structure=settings.ats_weight_structure,
            unknown_score=settings.ats_unknown_component_score,
        )

    def weights(self) -> dict[str, float]:
        return {
            "keywords": self.weight_keywords,
            "skills": self.weight_skills,
            "experience": self.weight_experience,
            "relevance": self.weight_relevance,
            "structure": self.weight_structure,
        }

    @property
    def version(self) -> str:
        """Changes whenever the formula or its parameters change, which marks older analyses as outdated."""
        raw = f"{ATS_SCORING_VERSION}|{sorted(self.weights().items())}|{self.unknown_score}"
        return f"{ATS_SCORING_VERSION}-{hashlib.sha256(raw.encode()).hexdigest()[:12]}"


@dataclass(frozen=True)
class KeywordResult:
    keyword: str
    kind: Literal["skill", "domain_term"]
    importance: KeywordImportance
    match_type: MatchType
    credit: float
    sections: list[str]


@dataclass
class ComponentResult:
    score: float | None
    weight: float
    explanation: list[str]
    contribution: float = 0.0

    @property
    def status(self) -> str:
        return "known" if self.score is not None else "unknown"


@dataclass
class AtsResult:
    overall: float
    label: str
    components: dict[str, ComponentResult]
    keywords: list[KeywordResult]
    skills: dict[str, Any]
    experience: dict[str, Any]
    relevance: dict[str, Any]
    unknown_components: list[str]
    unknown_component_value: float
    data_completeness: float
    scoring_version: str
    summary: list[str] = field(default_factory=list)
    keyword_basis: str = "none"  # required | preferred | mentioned | none

    def keyword_rows(self) -> list[dict[str, Any]]:
        return [asdict(item) for item in self.keywords]


def _round(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 1)


def _share(results: list[KeywordResult]) -> float:
    return sum(item.credit for item in results) / len(results)


# --------------------------------------------------------------------------- keywords
def _phrase_pattern(term: str) -> re.Pattern[str]:
    escaped = re.escape(normalize_space(term)).replace(r"\ ", r"[\s-]+")
    return re.compile(rf"(?<![\w]){escaped}(?![\w])", re.I)


def _assess_skill(skill: str, importance: KeywordImportance, jd_text: str, facts: ResumeFacts) -> KeywordResult:
    locations = facts.skill_locations()
    if skill not in locations:
        return KeywordResult(skill, "skill", importance, "missing", 0.0, [])
    jd_forms = surface_forms(jd_text, skill) or {key(skill)}
    resume_forms = surface_forms(facts.text, skill)
    match: MatchType = "exact" if jd_forms & resume_forms else "synonym"
    return KeywordResult(skill, "skill", importance, match, MATCH_CREDIT[match], sorted(locations[skill]))


def _assess_term(term: str, importance: KeywordImportance, facts: ResumeFacts) -> KeywordResult:
    pattern = _phrase_pattern(term)
    sections = sorted({
        "other" if section.name == "header" else section.name
        for section in facts.sections for line in section.lines if pattern.search(line)
    })
    if sections:
        return KeywordResult(term, "domain_term", importance, "exact", MATCH_CREDIT["exact"], sections)
    tokens = content_tokens(term)
    if len(tokens) >= 2:
        for section in facts.sections:
            for line in section.lines:
                if tokens <= content_tokens(line):
                    where = "other" if section.name == "header" else section.name
                    return KeywordResult(term, "domain_term", importance, "contextual", MATCH_CREDIT["contextual"],
                                         [where])
    return KeywordResult(term, "domain_term", importance, "missing", 0.0, [])


def assess_keywords(jd: JDRequirements, jd_text: str, facts: ResumeFacts) -> tuple[list[KeywordResult], str]:
    """Every distinct keyword of the job, assessed once. Returns (results, basis)."""
    required = list(dict.fromkeys(jd.required_skills))
    preferred = [skill for skill in dict.fromkeys(jd.preferred_skills) if skill not in required]
    basis = "required" if (required or any(t.importance == "required" for t in jd.domain_terms)) else (
        "preferred" if (preferred or jd.domain_terms) else ("mentioned" if jd.technical_keywords else "none")
    )
    results: list[KeywordResult] = []
    seen: set[str] = set()

    def add(item: KeywordResult) -> None:
        if key(item.keyword) not in seen:
            seen.add(key(item.keyword))
            results.append(item)

    if basis == "mentioned":
        for skill in jd.technical_keywords:
            add(_assess_skill(skill, "mentioned", jd_text, facts))
        return results, basis
    for skill in required:
        add(_assess_skill(skill, "required", jd_text, facts))
    for skill in preferred:
        add(_assess_skill(skill, "preferred", jd_text, facts))
    for term in sorted(jd.domain_terms, key=lambda item: item.importance != "required"):
        add(_assess_term(term.term, term.importance, facts))
    return _merge_alternatives(results, jd.alternatives), basis


_EVIDENCE_RANK = {"demonstrated": 3, "listed": 2, "summary_only": 1, "missing": 0}


def _merge_alternatives(results: list[KeywordResult], groups: list[list[str]]) -> list[KeywordResult]:
    """One result per either/or group: its best-evidenced member, or "A or B" when none is present."""
    by_key = {key(item.keyword): item for item in results}
    replace: dict[str, KeywordResult | None] = {}  # keyword key -> replacement (None = drop)
    for group in groups:
        members = [by_key[key(name)] for name in group if key(name) in by_key]
        if len(members) < 2:
            continue
        best = max(members, key=lambda item: (item.credit, _EVIDENCE_RANK[_skill_evidence(item.sections)]))
        if best.match_type == "missing":
            best = KeywordResult(" or ".join(item.keyword for item in members), best.kind, best.importance,
                                 "missing", 0.0, [])
        for index, item in enumerate(members):
            replace[key(item.keyword)] = best if index == 0 else None
    merged: list[KeywordResult] = []
    for item in results:
        if key(item.keyword) not in replace:
            merged.append(item)
        elif (replacement := replace[key(item.keyword)]) is not None:
            merged.append(replacement)
    return merged


def keyword_component(results: list[KeywordResult], basis: str, weight: float) -> ComponentResult:
    if basis == "none" or not results:
        return ComponentResult(None, weight, ["The job description names no keywords that can be compared."])
    counted = [item for item in results if item.importance == ("preferred" if basis == "preferred" else basis)]
    if basis == "mentioned":
        counted = results
    score = _round(100.0 * _share(counted))
    found = [item for item in counted if item.match_type != "missing"]
    noun = {"required": "required", "preferred": "preferred", "mentioned": "mentioned"}[basis]
    lines = [f"{len(found)} of {len(counted)} {noun} keywords appear in your resume."]
    synonyms = [item.keyword for item in counted if item.match_type == "synonym"]
    contextual = [item.keyword for item in counted if item.match_type == "contextual"]
    missing = [item.keyword for item in counted if item.match_type == "missing"]
    if synonyms:
        lines.append("Matched through a different spelling or synonym: " + ", ".join(synonyms) + ".")
    if contextual:
        lines.append("Only matched by context, not as the exact term (half credit): " + ", ".join(contextual) + ".")
    if missing:
        lines.append("Not found: " + ", ".join(missing) + ".")
    if basis == "preferred":
        lines.append("The job lists no required keywords, so its preferred keywords were used.")
    elif basis == "mentioned":
        lines.append("The job has no requirements section, so skills mentioned anywhere in it were used.")
    else:
        preferred = [item for item in results if item.importance == "preferred"]
        if preferred:
            shown = sum(1 for item in preferred if item.match_type != "missing")
            lines.append(f"Preferred keywords ({shown} of {len(preferred)} found) do not affect this component.")
    lines.append("Each keyword counts once; repeating a keyword does not raise this score.")
    return ComponentResult(score, weight, lines)


# --------------------------------------------------------------------------- skills
def _skill_evidence(sections: list[str]) -> str:
    places = set(sections)
    if not places:
        return "missing"
    if places & DEMONSTRATED_SECTIONS:
        return "demonstrated"
    if places == {"summary"}:
        return "summary_only"
    return "listed"


def skill_component(results: list[KeywordResult], weight: float) -> tuple[ComponentResult, dict[str, Any]]:
    skills = [item for item in results if item.kind == "skill"]
    if not skills:
        return (
            ComponentResult(None, weight, ["The job description names no technical skills from the skill list."]),
            {"basis": "none", "rows": []},
        )
    rows = [
        {"skill": item.keyword, "importance": item.importance, "evidence": _skill_evidence(item.sections),
         "sections": item.sections}
        for item in skills
    ]
    required = [row for row in rows if row["importance"] in ("required", "mentioned")]
    preferred = [row for row in rows if row["importance"] == "preferred"]

    def coverage(group: list[dict[str, Any]]) -> float:
        return sum(SKILL_CREDIT[row["evidence"]] for row in group) / len(group)

    if required and preferred:
        basis, value = "required_and_preferred", REQUIRED_SHARE * coverage(required) + (1 - REQUIRED_SHARE) * coverage(preferred)
    elif required:
        basis, value = "required", coverage(required)
    else:
        basis, value = "preferred", coverage(preferred)
    score = _round(100.0 * value)

    def names(evidence: str) -> list[str]:
        return [row["skill"] for row in rows if row["evidence"] == evidence]

    lines: list[str] = []
    if basis == "required_and_preferred":
        lines.append(f"Required skills count for {int(REQUIRED_SHARE * 100)}% and preferred skills for "
                     f"{int(round((1 - REQUIRED_SHARE) * 100))}% of this component.")
    if names("demonstrated"):
        lines.append("Shown in experience, projects or certifications: " + ", ".join(names("demonstrated")) + ".")
    if names("listed"):
        lines.append("Listed but not shown in experience or projects (75% credit): " + ", ".join(names("listed")) + ".")
    if names("summary_only"):
        lines.append("Only mentioned in your summary (50% credit): " + ", ".join(names("summary_only")) + ".")
    if names("missing"):
        lines.append("Not found: " + ", ".join(names("missing")) + ".")
    return ComponentResult(score, weight, lines), {"basis": basis, "rows": rows}


# --------------------------------------------------------------------------- experience and education
def _education_rank(texts: list[str]) -> int | None:
    best: int | None = None
    for text in texts:
        for _level, rank, pattern in EDUCATION_PATTERNS:
            if pattern.search(text):
                best = max(best or 0, rank)
    return best


def experience_component(
    jd: JDRequirements, facts: ResumeFacts, today: date, weight: float, unknown_value: float
) -> tuple[ComponentResult, dict[str, Any]]:
    """Years of experience (75%) and required education (25%), when the job states them.

    A part the job states but that cannot be assessed counts as ``unknown_value``,
    so the other part can never stand in for it.
    """
    details: dict[str, Any] = {"years": None, "education": None, "relevant_roles": []}
    lines: list[str] = []
    parts: list[tuple[float, float | None]] = []  # (share, score or None when not assessable)
    years_share = YEARS_SHARE if any(item.importance == "required" for item in jd.education) else 1.0
    entries = list(facts.data.work_experience) if facts.data is not None else []
    if entries:
        details["relevant_roles"] = relevant_roles(
            entries,
            JobRequirements(
                title=jd.job_title or "", required_skills=jd.required_skills, preferred_skills=jd.preferred_skills,
                mentioned_skills=jd.technical_keywords, experience_min=None, experience_max=None,
            ),
        )
    # Roles can only be related to a job that names skills or has a title.
    relatable = bool(jd.technical_keywords or (jd.job_title and content_tokens(jd.job_title)))

    if jd.experience is not None:
        low, high = jd.experience.min_years, jd.experience.max_years
        wanted = f"{low}+ years" if high is None else f"{low or 0}-{high} years"
        if facts.data is None:
            details["years"] = {"status": "unknown", "required_min": low, "required_max": high,
                                "note": "Structured work history is not available for this resume."}
            parts.append((years_share, None))
            lines.append(f"The job asks for {wanted}; your dated experience could not be measured because the "
                         "resume has no structured work history (AI extraction did not run).")
        elif not entries:
            details["years"] = {"status": "known", "fit": "no_experience", "score": 0.0, "required_min": low,
                                "required_max": high}
            parts.append((years_share, 0.0))
            lines.append(f"The job asks for {wanted}; no work experience was found in your resume.")
        else:
            candidate = candidate_experience(entries, today)
            fit = experience_fit(candidate, low, high)
            details["years"] = {
                "status": "known" if fit.score is not None else "unknown", "fit": fit.status, "score": fit.score,
                "required_min": low, "required_max": high, "candidate_min_years": candidate.min_years,
                "candidate_max_years": candidate.max_years, "undated_entries": candidate.undated_entries,
            }
            unrelated = fit.score is not None and relatable and not details["relevant_roles"]
            if unrelated:
                details["years"] |= {"status": "unknown", "fit": "unrelated", "score": None,
                                     "note": "None of your roles shares skills or title words with this job."}
            parts.append((years_share, None if unrelated else fit.score))
            if unrelated:
                lines.append(f"The job asks for {wanted}; you have {candidate.min_years:g} years of dated experience, "
                             "but none of your roles shares skills or title words with this job, so those years "
                             "are not counted toward it.")
            elif fit.score is None:
                lines.append(f"The job asks for {wanted}; your work dates are not precise enough to tell whether "
                             "you meet it.")
            else:
                have = (f"{candidate.min_years:g} years" if candidate.exact
                        else f"at least {candidate.min_years:g} years")
                verdict = {"meets": "which meets it", "above_range": "which is above the stated range",
                           "below": "which is below it"}.get(fit.status, "")
                lines.append(f"The job asks for {wanted}; your dated experience is {have}, {verdict}.")

    required_education = [item for item in jd.education if item.importance == "required"]
    if required_education:
        wanted_rank = min(EDUCATION_RANK[item.level] for item in required_education)
        equivalent = any(item.allows_equivalent_experience for item in required_education)
        texts = ([" ".join(filter(None, [item.degree, item.specialization])) for item in facts.data.education]
                 if facts.data is not None and facts.data.education else facts.section_lines("education"))
        rank = _education_rank(texts)
        if not texts:
            score, status = 0.0, "missing"
            lines.append("The job states an education requirement; no education was found in your resume.")
        elif rank is None:
            score, status = None, "unrecognised"
            lines.append("The job states an education requirement; the level of your education could not be "
                         "recognised from the text.")
        elif rank >= wanted_rank:
            score, status = 100.0, "meets"
            lines.append("Your education meets the stated education requirement.")
        elif equivalent:
            score, status = 50.0, "equivalent_possible"
            lines.append("Your education is below the stated level, but the job accepts equivalent experience. "
                         "This cannot be judged automatically, so it earns half credit.")
        else:
            score, status = 0.0, "below"
            lines.append("Your education appears to be below the stated requirement.")
        details["education"] = {"status": status, "score": score, "required_level": required_education[0].level,
                                "allows_equivalent_experience": equivalent}
        parts.append((1 - YEARS_SHARE if jd.experience is not None else 1.0, score))

    if details["relevant_roles"]:
        titles = [role["job_title"] for role in details["relevant_roles"] if role["job_title"]]
        if titles:
            lines.append("Roles related to this job: " + ", ".join(titles) + ".")

    if not parts or all(value is None for _, value in parts):
        if not parts:
            lines.insert(0, "The job does not state years of experience or a required education level.")
        return ComponentResult(None, weight, lines), details
    total_share = sum(share for share, _ in parts)
    if any(value is None for _, value in parts):
        lines.append(f"The part that could not be assessed counts as {unknown_value:g}/100.")
    score = _round(sum(share * (unknown_value if value is None else value) for share, value in parts) / total_share)
    return ComponentResult(score, weight, lines), details


# --------------------------------------------------------------------------- responsibilities
def _tokens_with_skills(text: str) -> set[str]:
    return content_tokens(text) | {f"skill:{skill}" for skill in find_skills(text)}


def _display_terms(text: str, shared: set[str]) -> list[str]:
    words = []
    for word in WORD_PATTERN.findall(normalize_space(text).casefold()):
        if stem(word) in shared and word not in words:
            words.append(word)
    return words[:8]


def relevance_component(jd: JDRequirements, facts: ResumeFacts, weight: float) -> tuple[ComponentResult, dict[str, Any]]:
    responsibilities = [item for item in jd.responsibilities if len(content_tokens(item)) >= 2][:MAX_RESPONSIBILITIES]
    if not responsibilities:
        return (
            ComponentResult(None, weight, ["The job description lists no responsibilities to compare with."]),
            {"rows": []},
        )
    units = [(unit.kind, _tokens_with_skills(unit.text)) for unit in facts.evidence_units()]
    rows: list[dict[str, Any]] = []
    for item in responsibilities:
        wanted = _tokens_with_skills(item)
        best_share, best_kind, best_shared = 0.0, None, set()
        for kind, tokens in units:
            shared = wanted & tokens
            share = len(shared) / len(wanted)
            if share > best_share:
                best_share, best_kind, best_shared = share, kind, shared
        status = "covered" if best_share >= COVERED_OVERLAP else ("partial" if best_share >= PARTIAL_OVERLAP else "missing")
        rows.append({
            "responsibility": item, "status": status, "overlap": round(best_share, 2),
            "evidence": best_kind if status != "missing" else None,
            "matched_terms": _display_terms(item, best_shared) + sorted(
                token.removeprefix("skill:") for token in best_shared if token.startswith("skill:")
            ),
        })
    credit = {"covered": 1.0, "partial": 0.5, "missing": 0.0}
    score = _round(100.0 * sum(credit[row["status"]] for row in rows) / len(rows))
    covered = sum(1 for row in rows if row["status"] == "covered")
    partial = sum(1 for row in rows if row["status"] == "partial")
    lines = [f"{covered} of {len(rows)} responsibilities are reflected in your experience or projects"
             + (f", {partial} partly." if partial else ".")]
    if not units:
        lines.append("No experience or project bullets were found to compare.")
    lines.append("Compared by shared content words and skills, not by meaning; rephrasing can change this part.")
    return ComponentResult(score, weight, lines), {"rows": rows}


# --------------------------------------------------------------------------- combine
def score_resume(
    *,
    jd: JDRequirements,
    jd_text: str,
    facts: ResumeFacts,
    checks: list[StructureCheck],
    today: date,
    config: AtsConfig,
) -> AtsResult:
    weights = config.weights()
    keywords, basis = assess_keywords(jd, jd_text, facts)
    components: dict[str, ComponentResult] = {"keywords": keyword_component(keywords, basis, weights["keywords"])}
    components["skills"], skills = skill_component(keywords, weights["skills"])
    keyword_score = components["keywords"].score
    unknown_value = min(config.unknown_score, keyword_score if keyword_score is not None else 0.0)
    components["experience"], experience = experience_component(
        jd, facts, today, weights["experience"], unknown_value
    )
    components["relevance"], relevance = relevance_component(jd, facts, weights["relevance"])
    failing = [check.label for check in checks if check.status == "fail"]
    warnings = [check.label for check in checks if check.status == "warning"]
    structure_lines = [f"{sum(1 for c in checks if c.status == 'pass')} of "
                       f"{sum(1 for c in checks if c.status != 'not_applicable')} applicable checks passed."]
    if failing:
        structure_lines.append("Failed: " + ", ".join(failing) + ".")
    if warnings:
        structure_lines.append("Warnings: " + ", ".join(warnings) + ".")
    components["structure"] = ComponentResult(structure_score(checks), weights["structure"], structure_lines)

    overall = 0.0
    known_weight = 0.0
    for component in components.values():
        value = component.score if component.score is not None else unknown_value
        if component.score is not None:
            known_weight += component.weight
        component.contribution = round(component.weight * value, 2)
        overall += component.weight * value
    overall = _round(overall)
    unknown = [name for name in COMPONENTS if components[name].score is None]

    summary = [f"Estimated ATS compatibility: {overall:g}/100 ({label_for(overall)})."]
    if unknown:
        summary.append(
            f"{len(unknown)} component(s) could not be assessed and count as {unknown_value:g} points each "
            "(never more than your keyword coverage)."
        )
    if jd.description_is_snippet:
        summary.append("Only an excerpt of the job description was available, so requirements may be incomplete.")
    return AtsResult(
        overall=overall,
        label=label_for(overall),
        components=components,
        keywords=keywords,
        skills=skills,
        experience=experience,
        relevance=relevance,
        unknown_components=unknown,
        unknown_component_value=unknown_value,
        data_completeness=round(known_weight, 2),
        scoring_version=config.version,
        summary=summary,
        keyword_basis=basis,
    )
