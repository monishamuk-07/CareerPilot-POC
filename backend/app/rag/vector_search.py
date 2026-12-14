"""Find the jobs whose embeddings are closest to a candidate's.

On PostgreSQL the search runs in the database with pgvector's cosine distance
operator (``<=>``). It is an exact search: no approximate index is used, so the
same inputs always return the same jobs in the same order. Other databases
(SQLite in the fast tests) fall back to the same exact computation in Python.

Only jobs the user may see are searched: active, not expired, and either shared
or the user's own manual jobs.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Float, bindparam, cast, select
from sqlalchemy.orm import Session

from app.models.embedding import JobEmbedding
from app.models.job import Job
from app.models.types import EMBEDDING_DIMENSIONS
from app.rag.embeddings import cosine


@dataclass(frozen=True)
class Neighbour:
    job_id: uuid.UUID
    similarity: float
    input_hash: str


def nearest_jobs(
    session: Session,
    vector: list[float],
    *,
    conditions: list[ColumnElement[bool]],
    model_name: str,
    limit: int,
) -> list[Neighbour]:
    base = (
        select(JobEmbedding.job_id, JobEmbedding.input_hash, JobEmbedding.embedding)
        .join(Job, Job.id == JobEmbedding.job_id)
        .where(JobEmbedding.model_name == model_name, *conditions)
    )
    if session.get_bind().dialect.name == "postgresql":
        from pgvector.sqlalchemy import Vector

        query_vector = cast(bindparam("query_vector", vector, type_=Vector(EMBEDDING_DIMENSIONS)), Vector(EMBEDDING_DIMENSIONS))
        distance = JobEmbedding.embedding.op("<=>", return_type=Float)(query_vector)
        rows = session.execute(base.order_by(distance, JobEmbedding.job_id).limit(limit)).all()
    else:
        rows = session.execute(base).all()

    # The similarity used for scoring is always computed here, in double precision,
    # so it is identical whichever database selected the rows.
    neighbours = [Neighbour(job_id, cosine(vector, embedding), input_hash) for job_id, input_hash, embedding in rows]
    neighbours.sort(key=lambda item: (-item.similarity, str(item.job_id)))
    return neighbours[:limit]
