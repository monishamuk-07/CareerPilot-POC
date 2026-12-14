"""Create resumes, resume_extractions, and candidate_profiles tables.

Revision ID: 0003_resume_intelligence
Revises: 0002_users_auth_sessions
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_resume_intelligence"
down_revision: str | None = "0002_users_auth_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# JSONB on PostgreSQL, JSON elsewhere (matches app.models.types.JSONDocument).
JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
STATUSES = "'uploaded', 'processing', 'completed', 'failed', 'needs_review'"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    """Create the resume intelligence tables with ownership constraints and indexes."""
    op.create_table(
        "resumes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("file_type", sa.String(length=10), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("extracted_char_count", sa.Integer(), nullable=True),
        sa.Column(
            "processing_status", sa.String(length=20), server_default=sa.text("'uploaded'"), nullable=False
        ),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("extraction_error", sa.String(length=500), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            f"processing_status IN ({STATUSES})", name=op.f("ck_resumes_processing_status_valid")
        ),
        sa.CheckConstraint("file_type IN ('pdf', 'docx')", name=op.f("ck_resumes_file_type_valid")),
        sa.CheckConstraint("file_size > 0", name=op.f("ck_resumes_file_size_positive")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_resumes_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resumes")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_resumes_storage_key")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_resumes_id_user_id")),
    )
    op.create_index(
        op.f("ix_resumes_user_id_created_at"), "resumes", ["user_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_resumes_user_id_processing_status"),
        "resumes",
        ["user_id", "processing_status"],
        unique=False,
    )

    op.create_table(
        "resume_extractions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("schema_version", sa.String(length=20), nullable=False),
        sa.Column("data", JSON_DOCUMENT, nullable=False),
        sa.Column("warnings", JSON_DOCUMENT, nullable=False),
        sa.Column("needs_review", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("llm_provider", sa.String(length=50), nullable=False),
        sa.Column("llm_model", sa.String(length=200), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["resume_id", "user_id"],
            ["resumes.id", "resumes.user_id"],
            name=op.f("fk_resume_extractions_resume_owner"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_resume_extractions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_extractions")),
        sa.UniqueConstraint("resume_id", name=op.f("uq_resume_extractions_resume_id")),
    )
    op.create_index(
        op.f("ix_resume_extractions_user_id"), "resume_extractions", ["user_id"], unique=False
    )

    op.create_table(
        "candidate_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source_resume_id", sa.Uuid(), nullable=True),
        sa.Column("schema_version", sa.String(length=20), nullable=False),
        sa.Column("user_overrides", JSON_DOCUMENT, nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["source_resume_id"],
            ["resumes.id"],
            name=op.f("fk_candidate_profiles_source_resume_id_resumes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_candidate_profiles_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_profiles")),
        sa.UniqueConstraint("user_id", name=op.f("uq_candidate_profiles_user_id")),
    )
    op.create_index(
        op.f("ix_candidate_profiles_source_resume_id"),
        "candidate_profiles",
        ["source_resume_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop the tables in dependency order. Uploaded files in storage are not touched."""
    op.drop_index(op.f("ix_candidate_profiles_source_resume_id"), table_name="candidate_profiles")
    op.drop_table("candidate_profiles")
    op.drop_index(op.f("ix_resume_extractions_user_id"), table_name="resume_extractions")
    op.drop_table("resume_extractions")
    op.drop_index(op.f("ix_resumes_user_id_processing_status"), table_name="resumes")
    op.drop_index(op.f("ix_resumes_user_id_created_at"), table_name="resumes")
    op.drop_table("resumes")
