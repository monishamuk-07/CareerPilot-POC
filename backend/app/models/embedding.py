"""Stored embeddings for jobs and candidate profiles (pgvector on PostgreSQL).

Each row remembers the model and a fingerprint of the exact text it was computed
from (``input_hash``). When the text or the model changes, the fingerprint no
longer matches and the embedding is recomputed; otherwise it is reused.
Embeddings are internal: no API response contains them.
"""

import uuid

from sqlalchemy import ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.types import EmbeddingVector


class JobEmbedding(TimestampMixin, Base):
    """One embedding per job (title, skills, responsibilities and description)."""

    __tablename__ = "job_embeddings"

    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Fingerprint of everything matching reads from the job (text, skills, experience).
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(EmbeddingVector(), nullable=False)


class CandidateEmbedding(TimestampMixin, Base):
    """One embedding per user, computed from the effective candidate profile.

    Contact details (name, email, phone, address, links) are never part of the text.
    """

    __tablename__ = "candidate_embeddings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(EmbeddingVector(), nullable=False)
