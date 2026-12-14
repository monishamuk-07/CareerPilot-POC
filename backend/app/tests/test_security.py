"""Unit tests for password hashing, JWT handling, CSRF derivation, and input rules.

These tests need no database.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core import security
from app.core.config import get_settings
from app.schemas.validators import normalize_full_name, validate_password_strength


# ------------------------------------------------------------------ password hashing
def test_hash_is_argon2id_and_not_plaintext() -> None:
    hashed = security.hash_password("Correct-horse-42")
    assert hashed.startswith("$argon2id$")
    assert "Correct-horse-42" not in hashed


def test_same_password_hashes_differently_each_time() -> None:
    assert security.hash_password("Correct-horse-42") != security.hash_password("Correct-horse-42")


def test_verify_password_accepts_correct_and_rejects_wrong() -> None:
    hashed = security.hash_password("Correct-horse-42")
    assert security.verify_password("Correct-horse-42", hashed) is True
    assert security.verify_password("correct-horse-42", hashed) is False


def test_verify_password_returns_false_for_corrupt_hash() -> None:
    assert security.verify_password("anything", "not-a-hash") is False


# ------------------------------------------------------------------ JWT
def test_token_round_trip_preserves_identity() -> None:
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    token, expires_at = security.create_access_token(user_id, session_id)

    claims = security.decode_access_token(token)

    assert claims.user_id == user_id
    assert claims.session_id == session_id
    assert abs((claims.expires_at - expires_at).total_seconds()) < 1


def test_expired_token_is_rejected() -> None:
    token, _ = security.create_access_token(
        uuid.uuid4(), uuid.uuid4(), expires_delta=timedelta(seconds=-5)
    )
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(token)


def test_token_signed_with_another_key_is_rejected() -> None:
    now = datetime.now(UTC)
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "access",
            "iss": security.TOKEN_ISSUER,
            "aud": security.TOKEN_AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        "a-completely-different-secret-key-of-good-length",
        algorithm="HS256",
    )
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(forged)


def test_unsigned_alg_none_token_is_rejected() -> None:
    now = datetime.now(UTC)
    unsigned = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "access",
            "iss": security.TOKEN_ISSUER,
            "aud": security.TOKEN_AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        key=None,
        algorithm="none",
    )
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(unsigned)


def test_token_with_wrong_audience_is_rejected() -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "typ": "access",
            "iss": security.TOKEN_ISSUER,
            "aud": "some-other-service",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(token)


@pytest.mark.parametrize("garbage", ["", "abc", "a.b.c", "Bearer x.y.z"])
def test_malformed_tokens_are_rejected(garbage: str) -> None:
    with pytest.raises(security.InvalidTokenError):
        security.decode_access_token(garbage)


# ------------------------------------------------------------------ CSRF
def test_csrf_token_is_bound_to_the_session() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    token = security.csrf_token_for_session(first)

    assert security.csrf_token_matches(first, token) is True
    assert security.csrf_token_matches(second, token) is False
    assert security.csrf_token_matches(first, None) is False
    assert security.csrf_token_matches(first, "") is False


# ------------------------------------------------------------------ input rules
@pytest.mark.parametrize(
    ("password", "message"),
    [
        ("Short1", "at least 10"),
        ("nodigitsatall", "number"),
        ("1234567890123", "letter"),
        ("aaaaaaaaa1", "too simple"),
        ("A1" + "x" * 127, "at most 128"),
    ],
)
def test_weak_passwords_are_rejected(password: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_password_strength(password)


def test_strong_password_is_accepted() -> None:
    assert validate_password_strength("Correct-horse-42") == "Correct-horse-42"


def test_full_name_is_trimmed_and_collapsed() -> None:
    assert normalize_full_name("  Ada   Lovelace ") == "Ada Lovelace"


@pytest.mark.parametrize("bad_name", ["   ", "Ada\x00Lovelace", "x" * 121])
def test_invalid_full_names_are_rejected(bad_name: str) -> None:
    with pytest.raises(ValueError):
        normalize_full_name(bad_name)
