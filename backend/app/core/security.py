"""Password hashing, JWT access tokens, and CSRF token derivation.

Design:
- Passwords are hashed with Argon2id (argon2-cffi, RFC 9106 defaults).
- Access tokens are short-lived JWTs signed with HS256 and carried in an
  HttpOnly cookie. Each token names a server-side session (``sid``) so a
  session can be revoked before the token expires (logout).
- The CSRF token is an HMAC of the session id. It is not stored anywhere:
  the server recomputes it, so it cannot be forged without the signing key.
"""

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

TOKEN_ISSUER = "careerpilot-api"
TOKEN_AUDIENCE = "careerpilot-web"
TOKEN_TYPE = "access"

_password_hasher = PasswordHasher()


# --------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    """Return an Argon2id hash of ``password``. The plaintext is never stored."""
    return _password_hasher.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    """Return True when ``password`` matches ``hashed_password``. Never raises on mismatch."""
    try:
        return _password_hasher.verify(hashed_password, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(hashed_password: str) -> bool:
    """Return True when the hash was made with weaker parameters than the current ones."""
    return _password_hasher.check_needs_rehash(hashed_password)


@lru_cache
def _dummy_hash() -> str:
    return _password_hasher.hash("timing-equaliser-not-a-real-password")


def burn_password_check_time(password: str) -> None:
    """Spend the same time as a real verification so unknown emails are not detectable by timing."""
    verify_password(password, _dummy_hash())


# --------------------------------------------------------------------------- tokens
class InvalidTokenError(Exception):
    """Raised when an access token is missing claims, expired, or has a bad signature."""


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """The verified identity carried by an access token."""

    user_id: uuid.UUID
    session_id: uuid.UUID
    expires_at: datetime


def create_access_token(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    expires_delta: timedelta | None = None,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Create a signed access token. Returns the token and its expiry time (UTC)."""
    settings = get_settings()
    issued_at = now or datetime.now(UTC)
    lifetime = expires_delta if expires_delta is not None else timedelta(
        minutes=settings.access_token_expire_minutes
    )
    expires_at = issued_at + lifetime
    payload = {
        "sub": str(user_id),
        "sid": str(session_id),
        "typ": TOKEN_TYPE,
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_at


def decode_access_token(token: str) -> AccessTokenClaims:
    """Verify signature, expiry, issuer, audience, and type. Raise InvalidTokenError otherwise."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],  # pinned: rejects "none" and algorithm swaps
            audience=TOKEN_AUDIENCE,
            issuer=TOKEN_ISSUER,
            options={"require": ["sub", "sid", "exp", "iat", "iss", "aud", "typ"]},
        )
        if payload["typ"] != TOKEN_TYPE:
            raise InvalidTokenError("Unexpected token type")
        return AccessTokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            session_id=uuid.UUID(payload["sid"]),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise InvalidTokenError("Invalid access token") from exc


# --------------------------------------------------------------------------- CSRF
def csrf_token_for_session(session_id: uuid.UUID) -> str:
    """Derive the CSRF token bound to one session (signed double-submit pattern)."""
    key = get_settings().jwt_secret_key.encode()
    return hmac.new(key, b"csrf:" + session_id.bytes, hashlib.sha256).hexdigest()


def csrf_token_matches(session_id: uuid.UUID, candidate: str | None) -> bool:
    """Constant-time comparison of a submitted CSRF token with the expected one."""
    if not candidate:
        return False
    return hmac.compare_digest(csrf_token_for_session(session_id), candidate)
