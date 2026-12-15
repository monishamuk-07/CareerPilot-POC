"""Rule-based interview preparation, used when no language model is configured or the model fails.

Questions come from the job's stated skills and responsibilities plus a fixed
set of common behavioural questions. Answer points are facts copied verbatim
from the profile (so they cannot overstate anything), chosen by the skill or
words they share with the question. Skills the job requires that the profile
does not show become honest "gap" entries.
"""

from app.ats.text import content_tokens
from app.copilot.context import JobContext
from app.copilot.facts import CandidateFacts, Fact
from app.job_discovery.skills import find_skills

BEHAVIORAL = (
    ("Tell me about a project you are proud of and your part in it.", ("project", "achievement", "role_bullet")),
    ("Describe a time you had to learn a new technology quickly.", ("role_bullet", "project_bullet")),
    ("Tell me about a disagreement with a colleague and how you resolved it.", ()),
    ("Describe a problem you solved that had a measurable result.", ("role_bullet", "achievement", "project_bullet")),
    ("Why are you interested in this role?", ("headline", "summary")),
)
MAX_SKILL_QUESTIONS = 6
MAX_ROLE_QUESTIONS = 3
MAX_POINTS = 3


def _evidence_for_skill(facts: CandidateFacts, skill: str) -> list[Fact]:
    found = [fact for fact in facts.facts
             if fact.kind in ("role_bullet", "project_bullet", "role", "project", "achievement")
             and skill in find_skills(fact.text)]
    return found[:MAX_POINTS]


def _evidence_for_text(facts: CandidateFacts, text: str, kinds: tuple[str, ...] | None = None) -> list[Fact]:
    tokens = content_tokens(text)
    scored = []
    for fact in facts.facts:
        if kinds is not None and fact.kind not in kinds:
            continue
        overlap = len(tokens & content_tokens(fact.text))
        if overlap >= 2 or kinds is not None:
            scored.append((overlap, fact))
    scored.sort(key=lambda item: -item[0])
    return [fact for _, fact in scored[:MAX_POINTS]]


def _points(evidence: list[Fact]) -> list[dict[str, object]]:
    return [{"text": fact.text, "fact_ids": [fact.id], "flags": []} for fact in evidence]


def rule_based_interview_prep(facts: CandidateFacts, job: JobContext) -> dict[str, object]:
    requirements = job.requirements
    candidate_skills = facts.skills
    questions: list[dict[str, object]] = []
    gaps: list[dict[str, object]] = []

    skills = list(dict.fromkeys([*requirements.required_skills, *requirements.preferred_skills]))
    for skill in skills:
        if skill in candidate_skills:
            if sum(1 for q in questions if q["category"] == "technical") >= MAX_SKILL_QUESTIONS:
                continue
            questions.append({
                "question": f"Tell us about a time you used {skill}. What did you build, and what would you do "
                            f"differently?",
                "category": "technical",
                "requirement": skill,
                "answer_points": _points(_evidence_for_skill(facts, skill)),
            })
        elif skill in requirements.required_skills and len(gaps) < 6:
            gaps.append({
                "requirement": skill,
                "question": f"This role uses {skill}. What is your experience with it?",
                "advice": f"Your profile does not show {skill}. Say so honestly, then mention related experience "
                          f"you do have and how you would get up to speed.",
            })

    for responsibility in requirements.responsibilities[:MAX_ROLE_QUESTIONS]:
        questions.append({
            "question": f"How would you approach this part of the role: {responsibility}",
            "category": "role",
            "requirement": responsibility,
            "answer_points": _points(_evidence_for_text(facts, responsibility)),
        })

    for question, kinds in BEHAVIORAL:
        questions.append({
            "question": question, "category": "behavioral", "requirement": None,
            "answer_points": _points(_evidence_for_text(facts, question, kinds)) if kinds else [],
        })
    return {"questions": questions, "gaps": gaps}
