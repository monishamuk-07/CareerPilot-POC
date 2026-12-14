"""Helpers shared by provider adapters."""

import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from app.job_sources.base import ProviderError

_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
# Plausible posting dates only: guards against epoch-zero and far-future values.
_MIN_DATE = datetime(2000, 1, 1, tzinfo=UTC)


def check_token(value: str, what: str) -> str:
    """Feed identifiers come from configuration and become URL path segments."""
    if not _TOKEN.match(value):
        raise ProviderError("invalid_config", f"The configured {what} is not valid", retryable=False)
    return value


def parse_datetime(value: Any) -> datetime | None:
    """ISO-8601 strings (with or without zone; naive means UTC) or epoch milliseconds."""
    parsed: datetime | None = None
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        try:
            parsed = datetime.fromtimestamp(value / 1000 if value > 10**11 else value, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00")
        # Trim fractional seconds beyond microseconds ("12:55:35.3870000").
        text = re.sub(r"(\.\d{6})\d+", r"\1", text)
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
    if parsed is None:
        return None
    parsed = parsed.astimezone(UTC)
    now = datetime.now(UTC)
    if parsed < _MIN_DATE or parsed.year > now.year + 2:
        return None
    return parsed


def validate_items[T: BaseModel](items: list[Any], model: type[T], limit: int) -> tuple[list[T], int]:
    """Validate each raw item; invalid ones are counted, not fatal."""
    valid: list[T] = []
    invalid = 0
    for item in items[:limit]:
        try:
            valid.append(model.model_validate(item))
        except ValidationError:
            invalid += 1
    return valid, invalid


def invalid_response(detail: str = "The provider returned data in an unexpected format") -> ProviderError:
    return ProviderError("invalid_response", detail, retryable=False)


def clean_str(value: Any, max_length: int = 500) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value[:max_length] or None
