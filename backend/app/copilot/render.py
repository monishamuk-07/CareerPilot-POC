"""Turn validated draft content into text, filling in the names on the server.

Stored content keeps [CANDIDATE_NAME] and [RECIPIENT] placeholders: the
candidate's current name (from the profile) and the recipient's name (from the
draft options) are filled in only when the draft is shown or exported.
"""

from typing import Any

from app.copilot.validation import CANDIDATE_PLACEHOLDER, RECIPIENT_PLACEHOLDER

LINKEDIN_MAX_CHARS = 300
CATEGORY_TITLES = {"technical": "Technical questions", "role": "Questions about the role",
                   "behavioral": "Behavioural questions"}


def _fill(text: str, candidate: str, recipient: str) -> str:
    return text.replace(CANDIDATE_PLACEHOLDER, candidate).replace(RECIPIENT_PLACEHOLDER, recipient)


def _sentences(items: list[dict[str, Any]], candidate: str, recipient: str) -> str:
    return " ".join(_fill(item["text"], candidate, recipient) for item in items)


def greeting(kind: str, recipient_name: str | None) -> str:
    if kind == "outreach_linkedin":
        return f"Hi {recipient_name.split()[0]}," if recipient_name else "Hi there,"
    return f"Dear {recipient_name}," if recipient_name else "Dear Hiring Manager,"


def render_text(kind: str, content: dict[str, Any], *, candidate_name: str | None, recipient_name: str | None,
                job_title: str | None = None) -> str:
    candidate = candidate_name or "[Your name]"
    recipient = recipient_name or "the hiring team"
    if kind == "cover_letter":
        body = "\n\n".join(_sentences(paragraph, candidate, recipient) for paragraph in content.get("paragraphs", []))
        return f"{greeting(kind, recipient_name)}\n\n{body}\n\nSincerely,\n{candidate}"
    if kind == "outreach_email":
        body = _sentences(content.get("sentences", []), candidate, recipient)
        subject = _fill(content.get("subject") or "", candidate, recipient)
        return f"Subject: {subject}\n\n{greeting(kind, recipient_name)}\n\n{body}\n\nBest regards,\n{candidate}"
    if kind == "outreach_linkedin":
        sentences = list(content.get("sentences", []))
        while True:
            text = f"{greeting(kind, recipient_name)} {_sentences(sentences, candidate, recipient)} {candidate}"
            if len(text) <= LINKEDIN_MAX_CHARS or len(sentences) <= 1:
                return text[:LINKEDIN_MAX_CHARS]
            sentences.pop()
    return _render_interview(content, candidate, recipient, job_title)


def _render_interview(content: dict[str, Any], candidate: str, recipient: str, job_title: str | None) -> str:
    lines = [f"Interview preparation{': ' + job_title if job_title else ''}", ""]
    for category, title in CATEGORY_TITLES.items():
        questions = [q for q in content.get("questions", []) if q.get("category") == category]
        if not questions:
            continue
        lines += [title, ""]
        for number, question in enumerate(questions, start=1):
            lines.append(f"{number}. {_fill(question['question'], candidate, recipient)}")
            if question.get("requirement"):
                lines.append(f"   Job requirement: {question['requirement']}")
            for point in question.get("answer_points", []):
                lines.append(f"   - {_fill(point['text'], candidate, recipient)}")
            if not question.get("answer_points"):
                lines.append("   - (No supporting facts in your profile: prepare this answer yourself.)")
        lines.append("")
    gaps = content.get("gaps", [])
    if gaps:
        lines += ["Requirements your profile does not show", ""]
        for gap in gaps:
            lines += [f"- {gap['requirement']}", f"  Likely question: {gap['question']}", f"  How to answer: {gap['advice']}"]
    return "\n".join(lines).strip()
