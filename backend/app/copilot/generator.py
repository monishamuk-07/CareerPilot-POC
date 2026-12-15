"""Generate one draft: ask the model, check every sentence against the facts, keep only what is supported.

The grounding check runs inside the structured-output loop: an answer with too
many unsupported sentences is sent back once per attempt with the reasons (codes
and counts only, never text), and fails as ``llm_ungrounded`` if the model keeps
producing them. Sentences that fail individually are dropped from an answer
that is otherwise acceptable, and counted in the validation summary.

Interview preparation falls back to rule-based questions when no model is
configured or the model fails; cover letters and outreach messages do not,
because a template would read like written claims.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.copilot.context import JobContext
from app.copilot.facts import CandidateFacts
from app.copilot.interview_rules import rule_based_interview_prep
from app.copilot.prompts import build_messages
from app.copilot.schemas import (
    GenerationOptions,
    LLMCoverLetter,
    LLMInterviewPrep,
    LLMOutreach,
    LLMSentence,
)
from app.copilot.validation import Checked, Tally, ValidationContext, check_text, requirement_in_job
from app.llm.base import LLMProvider
from app.llm.structured import StructuredLLM, StructuredOutputError

# An answer is accepted when at least this share of its sentences passes, and enough remain to read well.
MIN_ACCEPTED_SHARE = 0.6
MIN_SENTENCES = {"cover_letter": 3, "outreach_linkedin": 1, "outreach_email": 2}
LINKEDIN_MAX_CHARS = 300
MIN_INTERVIEW_QUESTIONS = 3
SCHEMAS: dict[str, type[BaseModel]] = {
    "cover_letter": LLMCoverLetter,
    "outreach_linkedin": LLMOutreach,
    "outreach_email": LLMOutreach,
    "interview_prep": LLMInterviewPrep,
}


class GenerationError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Draft:
    method: str  # "ai" | "rules"
    content: dict[str, Any]
    validation: dict[str, Any]


def _sentence(item: LLMSentence, context: ValidationContext, tally: Tally) -> dict[str, Any] | None:
    checked, reason = check_text(item.text, item.fact_ids, item.kind, context)
    if checked is None:
        tally.reject(reason or "rejected")
        return None
    tally.accepted += 1
    tally.needs_input = tally.needs_input or "needs_input" in checked.flags
    return _as_dict(checked)


def _as_dict(checked: Checked) -> dict[str, Any]:
    return {"text": checked.text, "fact_ids": checked.fact_ids, "flags": checked.flags}


def _enough(tally: Tally, minimum: int, sentences: list[dict[str, Any]]) -> str | None:
    total = tally.accepted + tally.rejected
    if len(sentences) < minimum or (total and tally.accepted / total < MIN_ACCEPTED_SHARE):
        return tally.summary() + ". Use only the candidate facts, and cite fact ids for every claim."
    if not any(sentence["fact_ids"] for sentence in sentences):
        return "No sentence relates the candidate's facts to the job. Cite fact ids for the claims."
    return None


def _cover_letter(answer: LLMCoverLetter, context: ValidationContext) -> tuple[dict[str, Any], Tally]:
    tally = Tally()
    paragraphs = []
    for paragraph in answer.paragraphs:
        kept = [s for s in (_sentence(item, context, tally) for item in paragraph.sentences) if s is not None]
        if kept:
            paragraphs.append(kept)
    return {"paragraphs": paragraphs}, tally


def _outreach(answer: LLMOutreach, context: ValidationContext, kind: str) -> tuple[dict[str, Any], Tally]:
    tally = Tally()
    sentences = [s for s in (_sentence(item, context, tally) for item in answer.sentences) if s is not None]
    subject = None
    if kind == "outreach_email":
        default = f"{context.job_title} application" if context.job_title else "Application"
        checked, _reason = check_text(answer.subject or "", [], "motivation", context) if answer.subject else (None, None)
        subject = checked.text if checked is not None and not checked.flags else default
    return {"subject": subject, "sentences": sentences}, tally


def _interview(answer: LLMInterviewPrep, context: ValidationContext) -> tuple[dict[str, Any], Tally]:
    tally = Tally()
    questions = []
    for item in answer.questions:
        question, reason = check_text(item.question, [], "motivation", context)
        if question is None:
            tally.reject(f"question_{reason}")
            continue
        points = []
        for point in item.answer_points:
            checked, point_reason = check_text(point.text, point.fact_ids, "claim", context)
            if checked is None:
                tally.reject(point_reason or "rejected")
                continue
            tally.accepted += 1
            tally.needs_input = tally.needs_input or "needs_input" in checked.flags
            points.append(_as_dict(checked))
        tally.accepted += 1
        questions.append({"question": question.text, "category": item.category,
                          "requirement": requirement_in_job(item.requirement, context), "answer_points": points})
    gaps = []
    for gap in answer.gaps:
        requirement = requirement_in_job(gap.requirement, context)
        question, _ = check_text(gap.question, [], "motivation", context)
        advice, reason = check_text(gap.advice, [], "advice", context)
        if requirement is None or question is None or advice is None:
            tally.reject(f"gap_{reason or 'not_in_job'}")
            continue
        tally.accepted += 1
        gaps.append({"requirement": requirement, "question": question.text, "advice": advice.text})
    return {"questions": questions, "gaps": gaps}, tally


def _fit_linkedin(content: dict[str, Any], budget: int) -> None:
    """Drop trailing sentences until the message fits LinkedIn's limit (always keep the first)."""
    sentences = content["sentences"]
    while len(sentences) > 1 and len(" ".join(s["text"] for s in sentences)) > budget:
        sentences.pop()


class DraftGenerator:
    def __init__(self, provider: LLMProvider | None, *, max_attempts: int = 3,
                 sleep: Callable[[float], None] = time.sleep, max_jd_chars: int = 8_000) -> None:
        self._provider = provider
        self._llm = StructuredLLM(provider, max_attempts=max_attempts, sleep=sleep, label="Copilot AI") if provider else None
        self._max_jd_chars = max_jd_chars

    def generate(self, kind: str, facts: CandidateFacts, job: JobContext, options: GenerationOptions,
                 *, linkedin_budget: int = LINKEDIN_MAX_CHARS) -> Draft:
        context = ValidationContext(facts, job.jd_text, job.requirements, job.job_title, job.company_name)
        if self._llm is None:
            if kind == "interview_prep":
                return self._rules(facts, job, "llm_not_configured")
            raise GenerationError("llm_not_configured")

        result: dict[str, Any] = {}

        def check(answer: BaseModel) -> str | None:
            if kind == "cover_letter":
                content, tally = _cover_letter(answer, context)  # type: ignore[arg-type]
                sentences = [s for paragraph in content["paragraphs"] for s in paragraph]
                problem = _enough(tally, MIN_SENTENCES[kind], sentences)
            elif kind in ("outreach_linkedin", "outreach_email"):
                content, tally = _outreach(answer, context, kind)  # type: ignore[arg-type]
                if kind == "outreach_linkedin":
                    _fit_linkedin(content, linkedin_budget)
                problem = _enough(tally, MIN_SENTENCES[kind], content["sentences"])
            else:
                content, tally = _interview(answer, context)  # type: ignore[arg-type]
                problem = None if len(content["questions"]) >= MIN_INTERVIEW_QUESTIONS else (
                    tally.summary() + ". Ask questions about what the job description states.")
            if problem is None:
                result.update(content=content, tally=tally)
            return problem

        messages = build_messages(kind, facts, job, options, self._max_jd_chars)
        try:
            self._llm.ask(messages, SCHEMAS[kind], check=check)
        except StructuredOutputError as exc:
            if kind == "interview_prep":
                return self._rules(facts, job, exc.code)
            raise GenerationError(exc.code) from None
        tally: Tally = result["tally"]
        return Draft("ai", result["content"], tally.as_dict())

    @staticmethod
    def _rules(facts: CandidateFacts, job: JobContext, reason: str) -> Draft:
        content = rule_based_interview_prep(facts, job)
        questions: list[Any] = content["questions"]  # type: ignore[assignment]
        return Draft("rules", content, {"accepted": len(questions), "rejected": 0, "reasons": {},
                                        "needs_input": False, "ai_unavailable": reason})
