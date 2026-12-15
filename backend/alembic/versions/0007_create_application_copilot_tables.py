"""Create applications, application_status_events and application_documents (Phase 7).

Application tracker with status history, and generated drafts (cover letters,
outreach messages, interview preparation) with versions. JSON columns are JSONB
on PostgreSQL (JSON on SQLite). Linked jobs, resumes and ATS analyses use
ON DELETE SET NULL; deleting the user or the application cascades.

Revision ID: 0007_application_copilot
Revises: 0006_ats_analyzer
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007_application_copilot"
down_revision: str | None = "0006_ats_analyzer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
STATUSES = ("saved", "applied", "assessment", "interview", "offered", "rejected", "withdrawn")
KINDS = ("cover_letter", "outreach_linkedin", "outreach_email", "interview_prep")
DOCUMENT_STATUSES = ("queued", "running", "succeeded", "failed")
HAS_JOB = sa.text("job_id IS NOT NULL")
ACTIVE = sa.text("status IN ('queued', 'running')")


def _values(items: Sequence[str]) -> str:
    return ", ".join(f"'{item}'" for item in items)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("source_type", sa.String(length=10), nullable=False),
        sa.Column("job_title", sa.String(length=300), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("application_url", sa.String(length=2000), nullable=True),
        sa.Column("job_description", sa.Text(), nullable=True),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("ats_analysis_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_step", sa.String(length=200), nullable=True),
        sa.Column("next_step_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(f"status IN ({_values(STATUSES)})", name=op.f("ck_applications_status_valid")),
        sa.CheckConstraint(f"source_type IN ({_values(('job', 'custom'))})",
                           name=op.f("ck_applications_source_type_valid")),
        sa.CheckConstraint(
            "(source_type = 'custom' AND job_description IS NOT NULL) OR "
            "(source_type = 'job' AND job_description IS NULL)",
            name=op.f("ck_applications_description_matches_source"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_applications_user_id_users"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_applications_job_id_jobs"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], name=op.f("fk_applications_resume_id_resumes"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["ats_analysis_id"], ["ats_analyses.id"],
                                name=op.f("fk_applications_ats_analysis_id_ats_analyses"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_applications")),
    )
    op.create_index("ix_applications_user_id_status", "applications", ["user_id", "status"])
    op.create_index("ix_applications_user_id_updated_at", "applications", ["user_id", "updated_at"])
    op.create_index("ix_applications_job_id", "applications", ["job_id"])
    op.create_index("ix_applications_resume_id", "applications", ["resume_id"])
    op.create_index("ix_applications_ats_analysis_id", "applications", ["ats_analysis_id"])
    op.create_index("uq_applications_user_job", "applications", ["user_id", "job_id"], unique=True,
                    sqlite_where=HAS_JOB, postgresql_where=HAS_JOB)

    op.create_table(
        "application_status_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"from_status IS NULL OR from_status IN ({_values(STATUSES)})",
                           name=op.f("ck_application_status_events_from_status_valid")),
        sa.CheckConstraint(f"to_status IN ({_values(STATUSES)})",
                           name=op.f("ck_application_status_events_to_status_valid")),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"],
                                name=op.f("fk_application_status_events_application_id_applications"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_application_status_events_user_id_users"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_status_events")),
    )
    op.create_index("ix_application_status_events_application_id_occurred_at", "application_status_events",
                    ["application_id", "occurred_at"])
    op.create_index("ix_application_status_events_user_id", "application_status_events", ["user_id"])

    op.create_table(
        "application_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("options", JSON_DOCUMENT, nullable=False),
        sa.Column("method", sa.String(length=10), nullable=True),
        sa.Column("content", JSON_DOCUMENT, nullable=True),
        sa.Column("validation", JSON_DOCUMENT, nullable=True),
        sa.Column("edited_text", sa.Text(), nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("facts_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("jd_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("llm_provider", sa.String(length=50), nullable=True),
        sa.Column("llm_model", sa.String(length=200), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(f"kind IN ({_values(KINDS)})", name=op.f("ck_application_documents_kind_valid")),
        sa.CheckConstraint(f"status IN ({_values(DOCUMENT_STATUSES)})",
                           name=op.f("ck_application_documents_status_valid")),
        sa.CheckConstraint(f"method IS NULL OR method IN ({_values(('ai', 'rules'))})",
                           name=op.f("ck_application_documents_method_valid")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_application_documents_version_positive")),
        sa.UniqueConstraint("application_id", "kind", "version",
                            name=op.f("uq_application_documents_application_id")),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"],
                                name=op.f("fk_application_documents_application_id_applications"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_application_documents_user_id_users"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_documents")),
    )
    op.create_index("ix_application_documents_user_id_created_at", "application_documents", ["user_id", "created_at"])
    op.create_index("uq_application_documents_one_active", "application_documents", ["application_id", "kind"],
                    unique=True, sqlite_where=ACTIVE, postgresql_where=ACTIVE)


def downgrade() -> None:
    op.drop_index("uq_application_documents_one_active", table_name="application_documents")
    op.drop_index("ix_application_documents_user_id_created_at", table_name="application_documents")
    op.drop_table("application_documents")
    op.drop_index("ix_application_status_events_user_id", table_name="application_status_events")
    op.drop_index("ix_application_status_events_application_id_occurred_at", table_name="application_status_events")
    op.drop_table("application_status_events")
    op.drop_index("uq_applications_user_job", table_name="applications")
    op.drop_index("ix_applications_ats_analysis_id", table_name="applications")
    op.drop_index("ix_applications_resume_id", table_name="applications")
    op.drop_index("ix_applications_job_id", table_name="applications")
    op.drop_index("ix_applications_user_id_updated_at", table_name="applications")
    op.drop_index("ix_applications_user_id_status", table_name="applications")
    op.drop_table("applications")
