"""What matching reads from a candidate profile, and whether there is enough of it."""

from dataclasses import dataclass
from datetime import date

from app.matching.experience import CandidateExperience, candidate_experience
from app.matching.skills import CandidateSkills, candidate_skills
from app.rag.documents import fingerprint, profile_chunks
from app.schemas.profile import ProfileRead
from app.schemas.resume_extraction import WorkExperience


@dataclass(frozen=True)
class CandidateFacts:
    skills: CandidateSkills
    experience: CandidateExperience
    work_entries: list[WorkExperience]
    chunks: list[str]
    has_profile: bool

    @property
    def ready(self) -> bool:
        """Matching needs some work-related text; an empty profile cannot be matched."""
        return self.has_profile and bool(self.chunks)

    @property
    def missing(self) -> list[str]:
        """Profile areas that are empty (shown to the user as "partial data")."""
        gaps = []
        if not self.skills.evidence and not self.skills.unrecognised:
            gaps.append("skills")
        if not self.work_entries:
            gaps.append("work_experience")
        elif not self.experience.exact:
            gaps.append("work_dates")
        return gaps

    def fingerprint(self, model_name: str) -> str:
        """Changes whenever anything that affects matching changes (text, skills, or work dates)."""
        extra = {
            "skills": {name: sorted(sources) for name, sources in sorted(self.skills.evidence.items())},
            "work": [
                [entry.job_title, entry.start_date, entry.end_date, entry.is_current, sorted(entry.technologies)]
                for entry in self.work_entries
            ],
        }
        return fingerprint(model_name, self.chunks, extra)


def candidate_facts(profile: ProfileRead, today: date) -> CandidateFacts:
    entries = list(profile.work_experience.value)
    return CandidateFacts(
        skills=candidate_skills(profile),
        experience=candidate_experience(entries, today),
        work_entries=entries,
        chunks=profile_chunks(profile),
        has_profile=profile.has_profile,
    )
