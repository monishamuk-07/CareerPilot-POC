"""What the language model must return for each draft kind (validated with Pydantic before grounding).

Every statement about the candidate is a separate sentence or answer point that
cites the ids of the facts it relies on. The validator then checks each one
against those facts (app.copilot.validation).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SentenceKind = Literal["claim", "motivation"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class LLMSentence(_Model):
    text: str = Field(min_length=1, max_length=600)
    fact_ids: list[str] = Field(default_factory=list, max_length=8,
                                description="Ids of the facts this sentence relies on (required for claims)")
    kind: SentenceKind = Field(description="claim: about the candidate's experience, skills or results. "
                                           "motivation: interest in the role or company, or a closing line.")


class LLMParagraph(_Model):
    sentences: list[LLMSentence] = Field(min_length=1, max_length=8)


class LLMCoverLetter(_Model):
    paragraphs: list[LLMParagraph] = Field(min_length=1, max_length=6)


class LLMOutreach(_Model):
    subject: str | None = Field(default=None, max_length=150, description="Email subject (email only)")
    sentences: list[LLMSentence] = Field(min_length=1, max_length=10)


class LLMAnswerPoint(_Model):
    text: str = Field(min_length=1, max_length=500)
    fact_ids: list[str] = Field(default_factory=list, max_length=6)


class LLMQuestion(_Model):
    question: str = Field(min_length=5, max_length=400)
    category: Literal["technical", "behavioral", "role"]
    requirement: str | None = Field(default=None, max_length=400,
                                    description="The job-description line this question tests, copied exactly")
    answer_points: list[LLMAnswerPoint] = Field(default_factory=list, max_length=5)


class LLMGap(_Model):
    requirement: str = Field(min_length=1, max_length=400)
    question: str = Field(min_length=5, max_length=400)
    advice: str = Field(min_length=1, max_length=600)


class LLMInterviewPrep(_Model):
    questions: list[LLMQuestion] = Field(min_length=1, max_length=15)
    gaps: list[LLMGap] = Field(default_factory=list, max_length=8)


# --------------------------------------------------------------------------- user options
Tone = Literal["professional", "warm", "concise", "enthusiastic"]
Length = Literal["short", "medium", "long"]
RecipientRole = Literal["recruiter", "hiring_manager", "engineer", "other"]


class GenerationOptions(_Model):
    """Choices for one draft. ``recipient_name`` is shown in the draft but never sent to the language model."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tone: Tone = "professional"
    length: Length = "medium"
    focus_skills: list[str] = Field(default_factory=list, max_length=5,
                                    description="Skills from your profile to emphasise")
    recipient_role: RecipientRole | None = None
    recipient_name: str | None = Field(default=None, max_length=100,
                                       description="Used to greet the recipient; never sent to the AI")

    def for_model(self) -> dict[str, object]:
        """What the model may see: everything except the recipient's name."""
        return {"tone": self.tone, "length": self.length, "focus_skills": self.focus_skills,
                "recipient_role": self.recipient_role}
