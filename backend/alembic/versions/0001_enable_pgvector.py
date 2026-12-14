"""Enable the pgvector extension used for embedding storage.

Revision ID: 0001_enable_pgvector
Revises:
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_enable_pgvector"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the pgvector extension (requires the pgvector/pgvector Docker image)."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    """Drop the pgvector extension. Fails if any vector column still exists."""
    op.execute("DROP EXTENSION IF EXISTS vector")
