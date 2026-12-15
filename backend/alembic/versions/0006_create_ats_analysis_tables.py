"""Create ats_analyses and its result tables (ATS resume analyzer, Phase 6).

Tables: ats_analyses, ats_score_components, ats_keyword_results,
ats_structure_checks, ats_recommendations. JSON columns are JSONB on
PostgreSQL (JSON on SQLite, which the fast tests use). No vector columns.

Revision ID: 0006_ats_analyzer
Revises: 0005_job_matching
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import SchemaItem

# revision identifiers, used by Alembic.
revision: str = "0006_ats_analyzer"
down_revision: str | None = "0005_job_matching"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
ACTIVE = sa.text("status IN ('queued', 'running')")


def _values(*items: str) -> str:
    return ", ".join(f"'{item}'" for item in items)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _range(table: str, column: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(
        f"{column} IS NULL OR ({column} >= 0 AND {column} <= 100)", name=op.f(f"ck_{table}_{column}_range")
    )


def _child(table: str, *columns: sa.Column, constraints: Sequence[SchemaItem] = ()) -> None:
    op.create_table(
        table,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("analysis_id", sa.Uuid(), nullable=False),
        *columns,
        *constraints,
        sa.ForeignKeyConstraint(
            ["analysis_id"], ["ats_analyses.id"], name=op.f(f"fk_{table}_analysis_id_ats_analyses"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    )


def upgrade() -> None:
    op.create_table(
        "ats_analyses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("source_type", sa.String(length=10), nullable=False),
        sa.Column("job_title", sa.String(length=300), nullable=True),
        sa.Column("company_name", sa.String(length=200), nullable=True),
        sa.Column("job_description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_code", sa.String(length=50), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("overall_score", sa.Float(), nullable=True),
        sa.Column("label", sa.String(length=10), nullable=True),
        sa.Column("data_completeness", sa.Float(), nullable=True),
        sa.Column("resume_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("jd_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("scoring_version", sa.String(length=40), nullable=False),
        sa.Column("jd_requirements", JSON_DOCUMENT, nullable=True),
        sa.Column("details", JSON_DOCUMENT, nullable=True),
        sa.Column("ai_status", sa.String(length=20), nullable=True),
        sa.Column("llm_provider", sa.String(length=50), nullable=True),
        sa.Column("llm_model", sa.String(length=200), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            f"status IN ({_values('queued', 'running', 'succeeded', 'failed')})",
            name=op.f("ck_ats_analyses_status_valid"),
        ),
        sa.CheckConstraint(f"source_type IN ({_values('job', 'custom')})", name=op.f("ck_ats_analyses_source_type_valid")),
        sa.CheckConstraint(
            f"ai_status IS NULL OR ai_status IN ({_values('disabled', 'succeeded', 'partial', 'failed')})",
            name=op.f("ck_ats_analyses_ai_status_valid"),
        ),
        sa.CheckConstraint(
            "(source_type = 'custom' AND job_description IS NOT NULL) OR "
            "(source_type = 'job' AND job_description IS NULL)",
            name=op.f("ck_ats_analyses_description_matches_source"),
        ),
        _range("ats_analyses", "overall_score"),
        sa.CheckConstraint(
            "data_completeness IS NULL OR (data_completeness >= 0 AND data_completeness <= 1)",
            name=op.f("ck_ats_analyses_data_completeness_range"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_ats_analyses_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["resume_id", "user_id"], ["resumes.id", "resumes.user_id"],
            name="fk_ats_analyses_resume_owner", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_ats_analyses_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ats_analyses")),
    )
    op.create_index("ix_ats_analyses_user_id_created_at", "ats_analyses", ["user_id", "created_at"])
    op.create_index("ix_ats_analyses_user_id_resume_id", "ats_analyses", ["user_id", "resume_id"])
    op.create_index("ix_ats_analyses_job_id", "ats_analyses", ["job_id"])
    op.create_index(
        "uq_ats_analyses_one_active",
        "ats_analyses",
        ["user_id", "resume_id", "jd_fingerprint"],
        unique=True,
        sqlite_where=ACTIVE,
        postgresql_where=ACTIVE,
    )

    _child(
        "ats_score_components",
        sa.Column("component", sa.String(length=20), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("contribution", sa.Float(), nullable=False),
        sa.Column("explanation", JSON_DOCUMENT, nullable=False),
        constraints=(
            sa.CheckConstraint(
                f"component IN ({_values('keywords', 'skills', 'experience', 'relevance', 'structure')})",
                name=op.f("ck_ats_score_components_component_valid"),
            ),
            _range("ats_score_components", "score"),
            sa.CheckConstraint("weight >= 0 AND weight <= 1", name=op.f("ck_ats_score_components_weight_range")),
            sa.UniqueConstraint("analysis_id", "component", name=op.f("uq_ats_score_components_analysis_id")),
        ),
    )
    _child(
        "ats_keyword_results",
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("keyword", sa.String(length=100), nullable=False),
        sa.Column("keyword_key", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("importance", sa.String(length=20), nullable=False),
        sa.Column("match_type", sa.String(length=20), nullable=False),
        sa.Column("credit", sa.Float(), nullable=False),
        sa.Column("sections", JSON_DOCUMENT, nullable=False),
        constraints=(
            sa.CheckConstraint(f"kind IN ({_values('skill', 'domain_term')})", name=op.f("ck_ats_keyword_results_kind_valid")),
            sa.CheckConstraint(
                f"importance IN ({_values('required', 'preferred', 'mentioned')})",
                name=op.f("ck_ats_keyword_results_importance_valid"),
            ),
            sa.CheckConstraint(
                f"match_type IN ({_values('exact', 'synonym', 'contextual', 'missing')})",
                name=op.f("ck_ats_keyword_results_match_type_valid"),
            ),
            sa.CheckConstraint("credit >= 0 AND credit <= 1", name=op.f("ck_ats_keyword_results_credit_range")),
            sa.UniqueConstraint("analysis_id", "keyword_key", name=op.f("uq_ats_keyword_results_analysis_id")),
        ),
    )
    _child(
        "ats_structure_checks",
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("check_id", sa.String(length=40), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("message", sa.String(length=1000), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("details", JSON_DOCUMENT, nullable=False),
        constraints=(
            sa.CheckConstraint(
                f"status IN ({_values('pass', 'warning', 'fail', 'not_applicable')})",
                name=op.f("ck_ats_structure_checks_status_valid"),
            ),
            sa.UniqueConstraint("analysis_id", "check_id", name=op.f("uq_ats_structure_checks_analysis_id")),
        ),
    )
    _child(
        "ats_recommendations",
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("origin", sa.String(length=10), nullable=False),
        sa.Column("current_content", sa.Text(), nullable=True),
        sa.Column("issue", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("related_requirement", sa.String(length=400), nullable=True),
        sa.Column("requires_verification", sa.Boolean(), nullable=False),
        constraints=(
            sa.CheckConstraint(
                "category IN ('summary', 'skills', 'experience', 'projects', 'keywords', "
                "'section_organization', 'formatting')",
                name=op.f("ck_ats_recommendations_category_valid"),
            ),
            sa.CheckConstraint(f"origin IN ({_values('rule', 'ai')})", name=op.f("ck_ats_recommendations_origin_valid")),
            sa.UniqueConstraint("analysis_id", "position", name=op.f("uq_ats_recommendations_analysis_id")),
        ),
    )


def downgrade() -> None:
    op.drop_table("ats_recommendations")
    op.drop_table("ats_structure_checks")
    op.drop_table("ats_keyword_results")
    op.drop_table("ats_score_components")
    op.drop_index("uq_ats_analyses_one_active", table_name="ats_analyses")
    op.drop_index("ix_ats_analyses_job_id", table_name="ats_analyses")
    op.drop_index("ix_ats_analyses_user_id_resume_id", table_name="ats_analyses")
    op.drop_index("ix_ats_analyses_user_id_created_at", table_name="ats_analyses")
    op.drop_table("ats_analyses")
