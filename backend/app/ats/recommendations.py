"""Rule-based improvement recommendations (always available, no language model).

Every recommendation names the issue, what to change, why, and the job
requirement it relates to. Anything that would add a new claim to the resume
(a skill, a responsibility, a figure) is phrased conditionally ("if you have
genuinely ...") and marked ``requires_verification``: CareerPilot never
asserts that the candidate has a skill or achievement the resume does not show.
"""

from app.ats.resume_facts import ResumeFacts
from app.ats.schemas import JDRequirements, Recommendation
from app.ats.scoring import AtsResult
from app.ats.structure import StructureCheck
from app.job_discovery.skills import surface_forms

MAX_KEYWORD_RECOMMENDATIONS = 6
MAX_RESPONSIBILITY_RECOMMENDATIONS = 3
MAX_RULE_RECOMMENDATIONS = 18


def _rec(category: str, issue: str, suggestion: str, reason: str, *, requirement: str | None = None,
         verify: bool, current: str | None = None) -> Recommendation:
    return Recommendation(
        category=category,  # type: ignore[arg-type]
        origin="rule",
        current_content=current,
        issue=issue,
        suggestion=suggestion,
        reason=reason,
        related_requirement=requirement,
        requires_verification=verify,
    )


def rule_recommendations(
    jd: JDRequirements, jd_text: str, facts: ResumeFacts, result: AtsResult, checks: list[StructureCheck]
) -> list[Recommendation]:
    recs: list[Recommendation] = []
    by_id = {check.id: check for check in checks}

    # ---- missing keywords (required first)
    missing = [item for item in result.keywords if item.match_type == "missing"]
    missing.sort(key=lambda item: item.importance != "required")
    for item in missing[:MAX_KEYWORD_RECOMMENDATIONS]:
        level = {"required": "a required", "preferred": "a preferred", "mentioned": "a"}[item.importance]
        recs.append(_rec(
            "keywords",
            f"\"{item.keyword}\" is {level} keyword of this job and does not appear in your resume.",
            f"If you have genuinely used {item.keyword}, add it to your skills section and mention it in the role or "
            f"project where you used it. If you have not, do not add it; address the gap in a cover letter or by "
            f"building the experience.",
            "Applicant tracking systems and recruiters often search for the job's keywords literally.",
            requirement=item.keyword, verify=True,
        ))

    # ---- different spelling of a skill the resume already claims
    for item in result.keywords:
        if item.match_type != "synonym":
            continue
        yours = sorted(surface_forms(facts.text, item.keyword))
        jd_forms = sorted(surface_forms(jd_text, item.keyword))
        if not yours or not jd_forms:
            continue
        recs.append(_rec(
            "keywords",
            f"Your resume writes \"{yours[0]}\" where the job says \"{jd_forms[0]}\".",
            f"Use the job's wording alongside yours, for example \"{jd_forms[0]} ({yours[0]})\".",
            "Some systems match keywords literally and may not treat the two spellings as the same skill.",
            requirement=item.keyword, verify=False,
        ))

    # ---- skills listed but never shown in experience or projects
    for row in result.skills.get("rows", []):
        if row["importance"] == "preferred":
            continue
        if row["evidence"] == "listed":
            recs.append(_rec(
                "experience",
                f"{row['skill']} is listed but not shown in any role or project.",
                f"If you used {row['skill']} in a role or project, add a bullet to that entry describing what you did "
                "with it.",
                "Skills backed by experience are more convincing to recruiters and weigh more in this estimate.",
                requirement=row["skill"], verify=True,
            ))
        elif row["evidence"] == "summary_only":
            recs.append(_rec(
                "skills",
                f"{row['skill']} is only mentioned in your summary.",
                f"List {row['skill']} in your skills section, and if you used it in a role or project, describe it "
                "there.",
                "Parsers usually read skills from the skills section and from experience entries.",
                requirement=row["skill"], verify=True,
            ))

    # ---- responsibilities the resume does not reflect
    rows = [row for row in result.relevance.get("rows", []) if row["status"] == "missing"]
    for row in rows[:MAX_RESPONSIBILITY_RECOMMENDATIONS]:
        recs.append(_rec(
            "experience",
            "This responsibility of the job is not reflected in your experience or projects.",
            "If any of your roles or projects involved similar work, describe it in a bullet using the job's own "
            "terms. Do not describe work you have not done.",
            "Matching the job's responsibilities shows relevant experience to both systems and readers.",
            requirement=row["responsibility"], verify=True,
        ))

    # ---- structure
    if by_id.get("summary") and by_id["summary"].status != "pass":
        title = jd.job_title or "the target role"
        recs.append(_rec(
            "summary", "Your resume has no professional summary.",
            f"Add a two or three sentence summary at the top that connects your actual experience to {title}, using "
            "skills you can show elsewhere in the resume.",
            "A focused summary helps readers and puts relevant keywords near the top.",
            requirement=jd.job_title, verify=True,
        ))
    if by_id.get("skills_section") and by_id["skills_section"].status == "fail":
        recs.append(_rec(
            "section_organization", "No skills section was found.",
            "Add a section titled \"Skills\" listing the tools and technologies you have used, grouped if helpful.",
            "A plainly titled skills section is the most reliable place for systems to find keywords.",
            verify=False,
        ))
    if by_id.get("section_headings") and by_id["section_headings"].status != "pass":
        recs.append(_rec(
            "section_organization", by_id["section_headings"].message,
            "Use standard headings: Summary, Skills, Experience, Education, Projects, Certifications.",
            "Creative headings can stop a parser from recognising sections.",
            verify=False,
        ))
    if by_id.get("measurable_impact") and by_id["measurable_impact"].status == "warning":
        recs.append(_rec(
            "experience", by_id["measurable_impact"].message,
            "Where you have real figures (users served, time or cost saved, volume handled), add them to the bullet. "
            "Leave a bullet without a number rather than estimating one.",
            "Concrete results make impact clear, but invented numbers are easily exposed in interviews.",
            verify=True,
        ))
    for check_id in ("contact_info", "date_consistency", "parsing_quality", "empty_sections"):
        check = by_id.get(check_id)
        if check and check.status in ("warning", "fail"):
            recs.append(_rec(
                "formatting", check.message,
                {
                    "contact_info": "Put your email and phone number as plain text at the top of the first page.",
                    "date_consistency": "Give every role a start and end date in one format, such as \"Mar 2021 - "
                                        "Jun 2023\", and check that each end date follows its start date.",
                    "parsing_quality": "Export the resume as a text-based PDF or DOCX with a single-column layout, "
                                       "standard fonts and no text inside images.",
                    "empty_sections": "Remove empty headings and complete each entry with a title and employer or "
                                      "institution.",
                }[check_id],
                "Information a parser cannot read or place is effectively missing.",
                verify=check_id == "date_consistency",
            ))
    for check_id, category, suggestion in (
        ("length", "section_organization",
         "Shorten long bullets to one or two lines and keep the most relevant roles in detail."),
        ("keyword_repetition", "skills",
         "List each skill once and show it in context instead of repeating it."),
    ):
        check = by_id.get(check_id)
        if check and check.status == "warning":
            recs.append(_rec(category, check.message, suggestion,
                             "Concise, non-repetitive resumes are easier to scan and are not penalised as stuffing.",
                             verify=False))
    return recs[:MAX_RULE_RECOMMENDATIONS]
