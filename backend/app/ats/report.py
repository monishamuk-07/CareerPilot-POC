"""PDF report of one ATS analysis, rendered with PyMuPDF (already a dependency).

The report is built only from the owner's analysis detail (the same data the
API returns to them). It contains no contact details and no resume text other
than passages quoted in recommendations. All text is HTML-escaped before it is
laid out, so content from a job description cannot inject markup.
"""

import io
from datetime import datetime
from html import escape

import pymupdf

from app.schemas.ats import AnalysisDetail

COMPONENT_NAMES = {
    "keywords": "Required keyword coverage",
    "skills": "Technical skill alignment",
    "experience": "Experience alignment",
    "relevance": "Project and responsibility relevance",
    "structure": "Resume structure and readability",
}
MATCH_TEXT = {"exact": "Exact", "synonym": "Synonym", "contextual": "Contextual (partial)", "missing": "Missing"}
EVIDENCE_TEXT = {"demonstrated": "Shown in experience or projects", "listed": "Listed only",
                 "summary_only": "Summary only", "missing": "Not found"}
CHECK_TEXT = {"pass": "Pass", "warning": "Warning", "fail": "Fail", "not_applicable": "n/a"}
STALE_TEXT = {"resume_changed": "the resume changed", "job_changed": "the job description changed",
              "job_removed": "the job was removed", "scoring_changed": "the scoring settings changed"}

CSS = """
body { font-family: sans-serif; font-size: 9.5pt; color: #1e293b; }
h1 { font-size: 17pt; margin: 0 0 4pt 0; color: #0f172a; }
h2 { font-size: 12pt; margin: 14pt 0 4pt 0; color: #0f172a; border-bottom: 1px solid #cbd5e1; }
h3 { font-size: 10pt; margin: 8pt 0 2pt 0; }
p { margin: 2pt 0; }
.muted { color: #64748b; font-size: 8.5pt; }
.score { font-size: 22pt; font-weight: bold; color: #1d4ed8; }
.warn { color: #92400e; }
table { border-collapse: collapse; width: 100%; margin-top: 4pt; }
th, td { border: 1px solid #e2e8f0; padding: 3pt; text-align: left; vertical-align: top; }
th { font-weight: bold; border-bottom: 1.5px solid #94a3b8; }
/* No background colours: MuPDF's Story layout repaints them at wrong positions on later pages. */
ul { margin: 2pt 0 2pt 12pt; padding: 0; }
li { margin: 1pt 0; }
"""


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _score(value: float | None) -> str:
    return "Not assessed" if value is None else f"{value:g}/100"


def _list(items: list[str]) -> str:
    if not items:
        return "<p class='muted'>None</p>"
    return "<ul>" + "".join(f"<li>{_e(item)}</li>" for item in items) + "</ul>"


def report_html(detail: AnalysisDetail, generated_at: datetime) -> str:
    parts: list[str] = []
    target = detail.job_title or "Untitled job description"
    if detail.company_name:
        target += f" · {detail.company_name}"
    source = "CareerPilot job" if detail.source_type == "job" else "Pasted job description"
    parts.append("<h1>ATS compatibility report</h1>")
    parts.append(f"<p class='muted'>Generated {_e(generated_at.strftime('%d %b %Y %H:%M UTC'))} · "
                 f"Analysis calculated {_e(detail.finished_at.strftime('%d %b %Y %H:%M UTC') if detail.finished_at else '-')}</p>")
    parts.append("<table>"
                 f"<tr><th>Resume</th><td>{_e(detail.resume_filename or 'Resume')}</td></tr>"
                 f"<tr><th>Target job</th><td>{_e(target)} <span class='muted'>({_e(source)})</span></td></tr>"
                 "</table>")
    label = (detail.label or "").capitalize()
    parts.append(f"<p class='score'>{_e(_score(detail.overall_score))}</p>"
                 f"<p><b>{_e(label)}</b> · ATS compatibility estimate (not an employer's ATS score)</p>")
    if detail.is_stale:
        reasons = ", ".join(STALE_TEXT.get(reason, reason) for reason in detail.stale_reasons)
        parts.append(f"<p class='warn'>This analysis is out of date because {_e(reasons)}.</p>")
    parts.append(_list(detail.summary))

    parts.append("<h2>Score breakdown</h2><table><tr><th>Component</th><th>Weight</th><th>Score</th>"
                 "<th>Points</th><th>Why</th></tr>")
    for component in detail.components:
        parts.append(
            f"<tr><td>{_e(COMPONENT_NAMES[component.name])}</td><td>{round(component.weight * 100)}%</td>"
            f"<td>{_e(_score(component.score))}</td><td>{component.contribution:g}</td>"
            f"<td>{'<br/>'.join(_e(line) for line in component.explanation)}</td></tr>"
        )
    parts.append("</table>")

    parts.append("<h2>Keywords</h2>")
    if detail.keywords:
        parts.append("<table><tr><th>Keyword</th><th>Importance</th><th>Result</th><th>Found in</th></tr>")
        for item in detail.keywords:
            parts.append(f"<tr><td>{_e(item.keyword)}</td><td>{_e(item.importance)}</td>"
                         f"<td>{_e(MATCH_TEXT[item.match_type])}</td><td>{_e(', '.join(item.sections) or '-')}</td></tr>")
        parts.append("</table>")
    else:
        parts.append("<p class='muted'>The job description names no comparable keywords.</p>")

    parts.append("<h2>Skills analysis</h2>")
    if detail.skills.rows:
        parts.append("<table><tr><th>Skill</th><th>Importance</th><th>Evidence in your resume</th></tr>")
        for row in detail.skills.rows:
            parts.append(f"<tr><td>{_e(row.skill)}</td><td>{_e(row.importance)}</td>"
                         f"<td>{_e(EVIDENCE_TEXT[row.evidence])}</td></tr>")
        parts.append("</table>")
    else:
        parts.append("<p class='muted'>No technical skills to compare.</p>")

    experience = next((c for c in detail.components if c.name == "experience"), None)
    parts.append("<h2>Experience and education</h2>")
    parts.append(_list(experience.explanation if experience else []))

    if detail.responsibilities:
        parts.append("<h2>Responsibilities</h2><table><tr><th>Responsibility</th><th>Result</th><th>Shared terms</th></tr>")
        for row in detail.responsibilities:
            parts.append(f"<tr><td>{_e(row.responsibility)}</td><td>{_e(row.status)}</td>"
                         f"<td>{_e(', '.join(row.matched_terms) or '-')}</td></tr>")
        parts.append("</table>")

    parts.append("<h2>Structure checks</h2><table><tr><th>Check</th><th>Result</th><th>Details</th></tr>")
    for check in detail.structure_checks:
        parts.append(f"<tr><td>{_e(check.label)}</td><td>{_e(CHECK_TEXT[check.status])}</td>"
                     f"<td>{_e(check.message)}</td></tr>")
    parts.append("</table>")

    parts.append("<h2>Recommendations</h2>")
    if not detail.recommendations:
        parts.append("<p class='muted'>No recommendations.</p>")
    for index, rec in enumerate(detail.recommendations, start=1):
        flags = ["AI suggestion" if rec.origin == "ai" else "Rule-based"]
        if rec.requires_verification:
            flags.append("verify it is true before using it")
        parts.append(f"<h3>{index}. {_e(rec.issue)}</h3><p class='muted'>{_e(rec.category.replace('_', ' '))} · "
                     f"{_e('; '.join(flags))}</p>")
        if rec.current_content:
            parts.append(f"<p><b>Current:</b> {_e(rec.current_content)}</p>")
        parts.append(f"<p><b>Suggestion:</b> {_e(rec.suggestion)}</p><p><b>Why:</b> {_e(rec.reason)}</p>")
        if rec.related_requirement:
            parts.append(f"<p class='muted'>Related requirement: {_e(rec.related_requirement)}</p>")

    parts.append("<h2>Important limitations</h2>")
    parts.append(_list(detail.limitations))
    parts.append(f"<p class='muted'>Scoring version {_e(detail.formula.scoring_version)}. {_e(detail.formula.description)}</p>")
    return "<body>" + "".join(parts) + "</body>"


def render_report_pdf(detail: AnalysisDetail, generated_at: datetime) -> bytes:
    story = pymupdf.Story(html=report_html(detail, generated_at), user_css=CSS)
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    page = pymupdf.paper_rect("a4")
    area = page + (40, 40, -40, -40)
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(area)
        story.draw(device)
        writer.end_page()
    writer.close()
    return buffer.getvalue()
