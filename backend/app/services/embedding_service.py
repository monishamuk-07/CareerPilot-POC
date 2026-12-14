"""Keep stored embeddings in step with the content they were computed from.

An embedding is (re)computed only when its input fingerprint or the model
changed, so repeated refreshes are cheap and the same text is never embedded
twice. Jobs are processed in pages and committed per page, so a failure part
way through keeps the work already done.
"""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.models.embedding import CandidateEmbedding, JobEmbedding
from app.models.job import Job
from app.rag.documents import job_chunks, job_match_inputs
from app.rag.documents import fingerprint as make_fingerprint
from app.rag.embeddings import EmbeddingProvider, mean_pool

logger = logging.getLogger(__name__)

PAGE_SIZE = 100


@dataclass(frozen=True)
class EmbeddingStats:
    checked: int = 0
    embedded: int = 0


class EmbeddingService:
    def __init__(self, session: Session, provider: EmbeddingProvider) -> None:
        self._session = session
        self._provider = provider

    def _embed_documents(self, documents: list[list[str]]) -> list[list[float]]:
        """Embed several chunked documents in one batch; one pooled vector per document."""
        flat = [chunk for chunks in documents for chunk in chunks]
        vectors = self._provider.embed(flat)
        pooled: list[list[float]] = []
        position = 0
        for chunks in documents:
            pooled.append(mean_pool(vectors[position : position + len(chunks)]))
            position += len(chunks)
        return pooled

    def ensure_job_embeddings(self, conditions: list[ColumnElement[bool]]) -> EmbeddingStats:
        """Embed every job matching ``conditions`` whose embedding is missing or out of date."""
        model = self._provider.model_name
        checked = embedded = 0
        last_id: uuid.UUID | None = None
        while True:
            query = select(Job).where(*conditions).order_by(Job.id).limit(PAGE_SIZE)
            if last_id is not None:
                query = query.where(Job.id > last_id)
            jobs = list(self._session.scalars(query))
            if not jobs:
                break
            last_id = jobs[-1].id
            checked += len(jobs)
            stored = {
                row.job_id: row
                for row in self._session.scalars(
                    select(JobEmbedding).where(JobEmbedding.job_id.in_([job.id for job in jobs]))
                )
            }
            pending: list[tuple[Job, list[str], str]] = []
            for job in jobs:
                chunks = job_chunks(job)
                input_hash = make_fingerprint(model, chunks, job_match_inputs(job))
                current = stored.get(job.id)
                if current is not None and current.input_hash == input_hash and current.model_name == model:
                    continue
                pending.append((job, chunks, input_hash))
            if pending:
                vectors = self._embed_documents([chunks for _, chunks, _ in pending])
                for (job, _, input_hash), vector in zip(pending, vectors, strict=True):
                    row = stored.get(job.id)
                    if row is None:
                        self._session.add(
                            JobEmbedding(job_id=job.id, model_name=model, input_hash=input_hash, embedding=vector)
                        )
                    else:
                        row.model_name, row.input_hash, row.embedding = model, input_hash, vector
                self._session.commit()
                embedded += len(pending)
        if embedded:
            logger.info("Job embeddings updated: checked=%s embedded=%s model=%s", checked, embedded, model)
        return EmbeddingStats(checked=checked, embedded=embedded)

    def candidate_embedding(self, user_id: uuid.UUID, chunks: list[str], input_hash: str) -> list[float]:
        """The user's profile vector, recomputed only when the profile text or model changed."""
        model = self._provider.model_name
        row = self._session.get(CandidateEmbedding, user_id)
        if row is not None and row.input_hash == input_hash and row.model_name == model:
            return row.embedding
        vector = self._embed_documents([chunks])[0]
        if row is None:
            self._session.add(CandidateEmbedding(user_id=user_id, model_name=model, input_hash=input_hash, embedding=vector))
        else:
            row.model_name, row.input_hash, row.embedding = model, input_hash, vector
        self._session.flush()
        return vector
