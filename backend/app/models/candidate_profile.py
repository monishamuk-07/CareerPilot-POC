"""A user's candidate profile: AI-extracted data plus the user's own corrections."""

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.types import JSONDocument

if TYPE_CHECKING:
    from app.models.resume import Resume


class CandidateProfile(TimestampMixin, Base):
    """One profile per user.

    * ``source_resume_id`` points at the resume whose AI extraction currently
      supplies the AI values (the newest processed upload).
    * ``user_overrides`` maps field paths (e.g. ``personal.full_name``,
      ``skills.frameworks``, ``work_experience``) to user-confirmed values.
      Processing another resume only moves ``source_resume_id``: it never
      touches ``user_overrides``, so corrections are not lost.
    """

    __tablename__ = "candidate_profiles"
    __table_args__ = (UniqueConstraint("user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    source_resume_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    user_overrides: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)

    source_resume: Mapped["Resume | None"] = relationship(lazy="select")

    def __repr__(self) -> str:
        return f"<CandidateProfile id={self.id} user_id={self.user_id}>"
