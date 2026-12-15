"""The job a draft is written for: description text, structured requirements and the target company."""

from dataclasses import dataclass, field

from app.ats.jd_analysis import analyze_job_description
from app.ats.schemas import JDRequirements
from app.ats.text import fingerprint


@dataclass
class JobContext:
    job_title: str
    company_name: str | None
    jd_text: str
    requirements: JDRequirements = field(default_factory=JDRequirements)
    # Keywords a linked ATS analysis found missing from the resume (to steer interview gap questions).
    missing_keywords: list[str] = field(default_factory=list)

    @classmethod
    def build(cls, job_title: str, company_name: str | None, jd_text: str,
              missing_keywords: list[str] | None = None) -> "JobContext":
        return cls(job_title, company_name, jd_text, analyze_job_description(jd_text),
                   list(missing_keywords or [])[:20])

    @property
    def fingerprint(self) -> str:
        return fingerprint("job", self.job_title, self.company_name or "", self.jd_text)
