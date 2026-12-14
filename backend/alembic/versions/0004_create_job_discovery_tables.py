"""Create jobs, job_source_listings, and job_ingestion_runs; add users.is_admin.

Revision ID: 0004_job_discovery
Revises: 0003_resume_intelligence
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_job_discovery"
down_revision: str | None = "0003_resume_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
EMPLOYMENT = "'full_time', 'part_time', 'contract', 'temporary', 'internship', 'unknown'"
WORKPLACE = "'remote', 'hybrid', 'onsite', 'unknown'"
URL_KINDS = "'employer', 'aggregator', 'unverified', 'none'"
INTERVALS = "'year', 'month', 'week', 'day', 'hour'"
MATCH_METHODS = "'new', 'url', 'content'"
RUN_STATUSES = "'running', 'succeeded', 'partial', 'failed'"
RUN_TRIGGERS = "'scheduled', 'manual', 'cli'"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _counter(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default=sa.text("0"), nullable=False)


def upgrade() -> None:
    """Add the job discovery tables and the operator flag on users."""
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("is_admin", sa.Boolean(), server_default=sa.false(), nullable=False))

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("source_job_id", sa.String(length=200), nullable=False),
        sa.Column("source_url", sa.String(length=2000), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("title_normalized", sa.String(length=300), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=True),
        sa.Column("company_normalized", sa.String(length=200), nullable=True),
        sa.Column("company_website", sa.String(length=500), nullable=True),
        sa.Column("location", sa.String(length=300), nullable=True),
        sa.Column("location_normalized", sa.String(length=300), nullable=True),
        sa.Column("country", sa.String(length=2), nullable=True),
        sa.Column("employment_type", sa.String(length=20), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("workplace_type", sa.String(length=10), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("description_is_snippet", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("responsibilities", JSON_DOCUMENT, nullable=False),
        sa.Column("required_skills", JSON_DOCUMENT, nullable=False),
        sa.Column("preferred_skills", JSON_DOCUMENT, nullable=False),
        sa.Column("skills", JSON_DOCUMENT, nullable=False),
        sa.Column("experience_min", sa.Integer(), nullable=True),
        sa.Column("experience_max", sa.Integer(), nullable=True),
        sa.Column("salary_min", sa.Float(), nullable=True),
        sa.Column("salary_max", sa.Float(), nullable=True),
        sa.Column("salary_currency", sa.String(length=3), nullable=True),
        sa.Column("salary_interval", sa.String(length=10), nullable=True),
        sa.Column("salary_is_estimated", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("application_url", sa.String(length=2000), nullable=True),
        sa.Column("application_url_kind", sa.String(length=20), server_default=sa.text("'none'"), nullable=False),
        sa.Column("canonical_url", sa.String(length=2000), nullable=True),
        sa.Column("canonical_url_hash", sa.String(length=64), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("dedup_key", sa.String(length=64), nullable=True),
        sa.Column("field_sources", JSON_DOCUMENT, nullable=False),
        *_timestamps(),
        sa.CheckConstraint(f"employment_type IN ({EMPLOYMENT})", name=op.f("ck_jobs_employment_type_valid")),
        sa.CheckConstraint(f"workplace_type IN ({WORKPLACE})", name=op.f("ck_jobs_workplace_type_valid")),
        sa.CheckConstraint(
            f"application_url_kind IN ({URL_KINDS})", name=op.f("ck_jobs_application_url_kind_valid")
        ),
        sa.CheckConstraint(
            f"salary_interval IS NULL OR salary_interval IN ({INTERVALS})",
            name=op.f("ck_jobs_salary_interval_valid"),
        ),
        sa.CheckConstraint(
            "experience_min IS NULL OR experience_min >= 0", name=op.f("ck_jobs_experience_min_non_negative")
        ),
        sa.CheckConstraint(
            "experience_min IS NULL OR experience_max IS NULL OR experience_min <= experience_max",
            name=op.f("ck_jobs_experience_range_valid"),
        ),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name=op.f("ck_jobs_salary_range_valid"),
        ),
        sa.CheckConstraint(
            "(source = 'manual' AND owner_user_id IS NOT NULL) OR "
            "(source <> 'manual' AND owner_user_id IS NULL)",
            name=op.f("ck_jobs_owner_matches_source"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name=op.f("fk_jobs_owner_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
        sa.UniqueConstraint("source", "source_job_id", name=op.f("uq_jobs_source_source_job_id")),
    )
    op.create_index("ix_jobs_active_posted", "jobs", ["is_active", "posted_at"], unique=False)
    op.create_index("ix_jobs_owner_user_id_created_at", "jobs", ["owner_user_id", "created_at"], unique=False)
    op.create_index("ix_jobs_dedup_key", "jobs", ["dedup_key"], unique=False)
    op.create_index("ix_jobs_canonical_url_hash", "jobs", ["canonical_url_hash"], unique=False)
    op.create_index("ix_jobs_content_hash", "jobs", ["content_hash"], unique=False)
    op.create_index("ix_jobs_country", "jobs", ["country"], unique=False)
    op.create_index("ix_jobs_expires_at", "jobs", ["expires_at"], unique=False)

    op.create_table(
        "job_source_listings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("source_job_id", sa.String(length=200), nullable=False),
        sa.Column("source_feed", sa.String(length=300), nullable=False),
        sa.Column("source_url", sa.String(length=2000), nullable=True),
        sa.Column("application_url", sa.String(length=2000), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("match_method", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            f"match_method IN ({MATCH_METHODS})", name=op.f("ck_job_source_listings_match_method_valid")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_job_source_listings_job_id_jobs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_source_listings")),
        sa.UniqueConstraint(
            "source", "source_job_id", name=op.f("uq_job_source_listings_source_source_job_id")
        ),
    )
    op.create_index("ix_job_source_listings_job_id", "job_source_listings", ["job_id"], unique=False)
    op.create_index(
        "ix_job_source_listings_feed_active", "job_source_listings", ["source_feed", "is_active"], unique=False
    )

    op.create_table(
        "job_ingestion_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        _counter("feeds_total"),
        _counter("feeds_succeeded"),
        _counter("fetched"),
        _counter("created"),
        _counter("updated"),
        _counter("unchanged"),
        _counter("linked_duplicates"),
        _counter("invalid"),
        _counter("deactivated"),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("feed_errors", JSON_DOCUMENT, nullable=False),
        *_timestamps(),
        sa.CheckConstraint(f"status IN ({RUN_STATUSES})", name=op.f("ck_job_ingestion_runs_status_valid")),
        sa.CheckConstraint(f"trigger IN ({RUN_TRIGGERS})", name=op.f("ck_job_ingestion_runs_trigger_valid")),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
            name=op.f("fk_job_ingestion_runs_requested_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_ingestion_runs")),
    )
    op.create_index(
        "ix_job_ingestion_runs_source_started_at", "job_ingestion_runs", ["source", "started_at"], unique=False
    )
    op.create_index(
        "uq_job_ingestion_runs_one_running",
        "job_ingestion_runs",
        ["source"],
        unique=True,
        sqlite_where=sa.text("status = 'running'"),
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    """Drop the job tables and the operator flag. User accounts are kept."""
    op.drop_index("uq_job_ingestion_runs_one_running", table_name="job_ingestion_runs")
    op.drop_index("ix_job_ingestion_runs_source_started_at", table_name="job_ingestion_runs")
    op.drop_table("job_ingestion_runs")
    op.drop_index("ix_job_source_listings_feed_active", table_name="job_source_listings")
    op.drop_index("ix_job_source_listings_job_id", table_name="job_source_listings")
    op.drop_table("job_source_listings")
    for name in (
        "ix_jobs_expires_at",
        "ix_jobs_country",
        "ix_jobs_content_hash",
        "ix_jobs_canonical_url_hash",
        "ix_jobs_dedup_key",
        "ix_jobs_owner_user_id_created_at",
        "ix_jobs_active_posted",
    ):
        op.drop_index(name, table_name="jobs")
    op.drop_table("jobs")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("is_admin")
