"""Custom column types shared by ORM models."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Dialect
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware datetime that is always stored and returned in UTC.

    PostgreSQL keeps the offset natively (``timestamptz``). Databases without
    timezone support (SQLite, used by the fast test suite) return naive values,
    which are re-labelled as UTC so comparisons in Python stay correct.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Naive datetimes are not allowed; use datetime.now(UTC)")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


# JSON documents: JSONB on PostgreSQL (indexable, compact), plain JSON elsewhere (SQLite tests).
JSONDocument = JSON().with_variant(JSONB(), "postgresql")


# Dimension of every stored embedding. The pgvector columns are created with this
# size, so a model producing another size needs a migration, not a setting.
EMBEDDING_DIMENSIONS = 384


class EmbeddingVector(TypeDecorator[list[float]]):
    """A fixed-size float vector: pgvector ``vector(384)`` on PostgreSQL, JSON elsewhere.

    Values are always plain ``list[float]`` in Python, whatever the dialect.
    """

    impl = JSON
    cache_ok = True

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS) -> None:
        super().__init__()
        self.dimensions = dimensions

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        if dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector

            return dialect.type_descriptor(Vector(self.dimensions))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Sequence[float] | None, dialect: Dialect) -> list[float] | None:
        if value is None:
            return None
        values = [float(item) for item in value]
        if len(values) != self.dimensions:
            raise ValueError(f"Expected a vector with {self.dimensions} dimensions, got {len(values)}")
        return values

    def process_result_value(self, value: Any, dialect: Dialect) -> list[float] | None:
        if value is None:
            return None
        return [float(item) for item in value]  # numpy array (pgvector) or list (JSON)
