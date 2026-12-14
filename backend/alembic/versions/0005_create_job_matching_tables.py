"""Create job_embeddings, candidate_embeddings, match_runs, and job_matches.

The ``vector`` extension itself was enabled in 0001_enable_pgvector; this
revision only adds the tables that use it. Embedding columns are
``vector(384)`` on PostgreSQL (JSON on SQLite, which the fast tests use).

No approximate (HNSW/IVFFlat) index is created on purpose: matching uses exact
cosine search so that results are deterministic. See the README.

Revision ID: 0005_job_matching
Revises: 0004_job_discovery
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0005_job_matching"
down_revision: str | None = "0004_job_discovery"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIMENSIONS = 384
VECTOR = sa.JSON().with_variant(Vector(EMBEDDING_DIMENSIONS), "postgresql")
JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
RUN_STATUSES = "'queued', 'running', 'succeeded', 'failed'"
RUN_TRIGGERS = "'manual', 'scheduled', 'cli'"
ACTIVE = sa.text("status IN ('queued', 'running')")


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _counter(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default=sa.text("0"), nullable=False)


def _score_check(column: str, nullable: bool = False) -> sa.CheckConstraint:
    condition = f"{column} >= 0 AND {column} <= 100"
    if nullable:
        condition = f"{column} IS NULL OR ({condition})"
    return sa.CheckConstraint(condition, name=op.f(f"ck_job_matches_{column}_range"))


def upgrade() -> None:
    op.create_table(
        "job_embeddings",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", VECTOR, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_job_embeddings_job_id_jobs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("job_id", name=op.f("pk_job_embeddings")),
    )
    op.create_table(
        "candidate_embeddings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", VECTOR, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_candidate_embeddings_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_candidate_embeddings")),
    )

    op.create_table(
        "match_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        _counter("attempts"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        _counter("jobs_considered"),
        _counter("jobs_embedded"),
        _counter("matches_saved"),
        _counter("matches_removed"),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(f"status IN ({RUN_STATUSES})", name=op.f("ck_match_runs_status_valid")),
        sa.CheckConstraint(f"trigger IN ({RUN_TRIGGERS})", name=op.f("ck_match_runs_trigger_valid")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_match_runs_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_match_runs")),
    )
    op.create_index("ix_match_runs_user_id_created_at", "match_runs", ["user_id", "created_at"])
    op.create_index(
        "uq_match_runs_one_active",
        "match_runs",
        ["user_id"],
        unique=True,
        sqlite_where=ACTIVE,
        postgresql_where=ACTIVE,
    )

    op.create_table(
        "job_matches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("overall_score", sa.Float(), nullable=False),
        sa.Column("semantic_score", sa.Float(), nullable=False),
        sa.Column("skill_score", sa.Float(), nullable=True),
        sa.Column("experience_score", sa.Float(), nullable=True),
        sa.Column("matched_skills", JSON_DOCUMENT, nullable=False),
        sa.Column("missing_skills", JSON_DOCUMENT, nullable=False),
        sa.Column("details", JSON_DOCUMENT, nullable=False),
        sa.Column("profile_hash", sa.String(length=64), nullable=False),
        sa.Column("job_hash", sa.String(length=64), nullable=False),
        sa.Column("scoring_version", sa.String(length=40), nullable=False),
        sa.Column("embedding_model", sa.String(length=200), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        _score_check("overall_score"),
        _score_check("semantic_score"),
        _score_check("skill_score", nullable=True),
        _score_check("experience_score", nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_job_matches_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_job_matches_job_id_jobs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["match_runs.id"], name=op.f("fk_job_matches_run_id_match_runs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_matches")),
        sa.UniqueConstraint("user_id", "job_id", name=op.f("uq_job_matches_user_id")),
    )
    op.create_index("ix_job_matches_user_id_overall_score", "job_matches", ["user_id", "overall_score"])
    op.create_index("ix_job_matches_job_id", "job_matches", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_job_matches_job_id", table_name="job_matches")
    op.drop_index("ix_job_matches_user_id_overall_score", table_name="job_matches")
    op.drop_table("job_matches")
    op.drop_index("uq_match_runs_one_active", table_name="match_runs")
    op.drop_index("ix_match_runs_user_id_created_at", table_name="match_runs")
    op.drop_table("match_runs")
    op.drop_table("candidate_embeddings")
    op.drop_table("job_embeddings")
