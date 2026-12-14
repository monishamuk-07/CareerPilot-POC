"""Reusable input rules for user-facing fields."""

import re
import unicodedata

PASSWORD_MIN_LENGTH = 10
# Upper bound keeps hashing cost predictable (protects against very long inputs).
PASSWORD_MAX_LENGTH = 128
FULL_NAME_MAX_LENGTH = 120

_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
_DIGIT = re.compile(r"\d")


def validate_password_strength(password: str) -> str:
    """Enforce length plus at least one letter and one digit.

    Follows NIST SP 800-63B guidance: length matters most, so the rules stay
    simple. Leading/trailing spaces are kept because they are part of the secret.
    """
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters long")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(f"Password must be at most {PASSWORD_MAX_LENGTH} characters long")
    if not _LETTER.search(password):
        raise ValueError("Password must contain at least one letter")
    if not _DIGIT.search(password):
        raise ValueError("Password must contain at least one number")
    if password.strip() == "" or len(set(password)) < 4:
        raise ValueError("Password is too simple")
    return password


def normalize_full_name(value: str) -> str:
    """Trim, collapse inner whitespace, and reject control characters."""
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("Full name contains invalid characters")
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("Full name is required")
    if len(cleaned) > FULL_NAME_MAX_LENGTH:
        raise ValueError(f"Full name must be at most {FULL_NAME_MAX_LENGTH} characters")
    return cleaned


def normalize_email(value: str) -> str:
    """Lower-case an already-validated email so uniqueness is case-insensitive."""
    return value.strip().lower()
