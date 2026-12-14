"""Structured data extracted by the AI pipeline from one resume version."""

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.types import JSONDocument

if TYPE_CHECKING:
    from app.models.resume import Resume


class ResumeExtraction(TimestampMixin, Base):
    """AI output for exactly one resume (unique ``resume_id``).

    This row is the machine's view of that resume and is never edited by the
    user. User corrections live in ``candidate_profiles.user_overrides``.
    The composite foreign key guarantees the extraction belongs to the same
    user as its resume.
    """

    __tablename__ = "resume_extractions"
    __table_args__ = (
        UniqueConstraint("resume_id"),
        ForeignKeyConstraint(
            ["resume_id", "user_id"],
            ["resumes.id", "resumes.user_id"],
            ondelete="CASCADE",
            name="fk_resume_extractions_resume_owner",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resume_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    warnings: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    llm_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    llm_model: Mapped[str] = mapped_column(String(200), nullable=False)

    resume: Mapped["Resume"] = relationship(back_populates="extraction")

    def __repr__(self) -> str:
        return f"<ResumeExtraction id={self.id} resume_id={self.resume_id}>"
