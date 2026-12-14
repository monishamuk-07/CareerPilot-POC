"""API tests for registration, login, session validation, and logout.

Run against SQLite by default, or PostgreSQL when TEST_DATABASE_URL is set.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.cookies import ACCESS_COOKIE_NAME, CSRF_COOKIE_NAME
from app.core import security
from app.models import AuthSession, User
from app.tests.helpers import (
    AUTH,
    STRONG_PASSWORD,
    access_token,
    csrf_headers,
    login,
    register,
    set_access_token,
)

SENSITIVE_KEYS = {"password", "hashed_password"}


# ------------------------------------------------------------------ registration
def test_register_creates_account_and_signs_in(client: TestClient, db: Session) -> None:
    response = register(client, email="Ada@Example.com")

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "ada@example.com"  # normalised to lower case
    assert body["full_name"] == "Ada Lovelace"
    assert body["is_active"] is True
    assert SENSITIVE_KEYS.isdisjoint(body)
    uuid.UUID(body["id"])

    stored = db.scalar(select(User).where(User.email == "ada@example.com"))
    assert stored is not None
    assert stored.hashed_password.startswith("$argon2id$")
    assert STRONG_PASSWORD not in stored.hashed_password


def test_register_sets_httponly_access_cookie_and_readable_csrf_cookie(client: TestClient) -> None:
    response = register(client)

    set_cookies = response.headers.get_list("set-cookie")
    access = next(c for c in set_cookies if c.startswith(f"{ACCESS_COOKIE_NAME}="))
    csrf = next(c for c in set_cookies if c.startswith(f"{CSRF_COOKIE_NAME}="))
    assert "HttpOnly" in access
    assert "HttpOnly" not in csrf
    for cookie in (access, csrf):
        assert "SameSite=lax" in cookie
        assert "Path=/" in cookie
    assert response.headers["cache-control"] == "no-store"


def test_register_rejects_duplicate_email_case_insensitively(client: TestClient) -> None:
    assert register(client, email="ada@example.com").status_code == 201

    response = register(client, email="ADA@example.com")

    assert response.status_code == 409
    assert response.json() == {"detail": "An account with this email already exists"}


@pytest.mark.parametrize("email", ["not-an-email", "ada@", "@example.com", "ada example@x.com"])
def test_register_rejects_invalid_email(client: TestClient, email: str) -> None:
    response = register(client, email=email)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "email"]


@pytest.mark.parametrize("password", ["short1", "onlyletterspassword", "12345678901234"])
def test_register_rejects_weak_password(client: TestClient, password: str) -> None:
    response = register(client, password=password)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]


def test_register_rejects_unknown_fields(client: TestClient) -> None:
    response = client.post(
        f"{AUTH}/register",
        json={
            "full_name": "Ada",
            "email": "ada@example.com",
            "password": STRONG_PASSWORD,
            "is_active": False,
        },
    )
    assert response.status_code == 422


def test_validation_errors_never_echo_the_password(client: TestClient) -> None:
    response = register(client, password="tooshort1")

    assert "tooshort1" not in response.text


# ------------------------------------------------------------------ login
def test_login_with_correct_credentials_starts_a_session(make_client, db: Session) -> None:  # type: ignore[no-untyped-def]
    register(make_client())
    browser = make_client()

    response = login(browser, email="ADA@example.com")

    assert response.status_code == 200
    assert response.json()["email"] == "ada@example.com"
    assert SENSITIVE_KEYS.isdisjoint(response.json())
    assert browser.get(f"{AUTH}/me").status_code == 200
    assert db.scalar(select(AuthSession).where(AuthSession.revoked_at.is_(None))) is not None


def test_login_with_wrong_password_is_rejected_generically(client: TestClient) -> None:
    register(client)
    client.cookies.clear()

    response = login(client, password="Wrong-password-99")

    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}
    assert ACCESS_COOKIE_NAME not in response.cookies


def test_login_with_unknown_email_gives_the_same_error(client: TestClient) -> None:
    response = login(client, email="nobody@example.com")

    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}


def test_login_to_disabled_account_is_refused(client: TestClient, db: Session) -> None:
    register(client)
    client.cookies.clear()
    user = db.scalar(select(User))
    assert user is not None
    user.is_active = False
    db.commit()

    response = login(client)

    assert response.status_code == 403


# ------------------------------------------------------------------ protected access
def test_me_returns_the_signed_in_user(client: TestClient) -> None:
    created = register(client).json()

    response = client.get(f"{AUTH}/me")

    assert response.status_code == 200
    assert response.json() == created
    assert response.headers["cache-control"] == "no-store"


def test_me_without_authentication_is_401(client: TestClient) -> None:
    response = client.get(f"{AUTH}/me")

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize("token", ["garbage", "a.b.c", "eyJhbGciOiJIUzI1NiJ9.e30.bad"])
def test_me_with_invalid_jwt_is_401(client: TestClient, token: str) -> None:
    set_access_token(client, token)

    response = client.get(f"{AUTH}/me")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or expired session"}


def test_me_with_expired_jwt_is_401(client: TestClient, db: Session) -> None:
    register(client)
    live_session = db.scalar(select(AuthSession))
    assert live_session is not None
    expired_token, _ = security.create_access_token(
        live_session.user_id,
        live_session.id,
        expires_delta=timedelta(minutes=10),
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    set_access_token(client, expired_token)

    response = client.get(f"{AUTH}/me")

    assert response.status_code == 401


def test_valid_jwt_for_unknown_session_is_401(client: TestClient) -> None:
    created = register(client).json()
    token, _ = security.create_access_token(uuid.UUID(created["id"]), uuid.uuid4())
    set_access_token(client, token)

    assert client.get(f"{AUTH}/me").status_code == 401


def test_jwt_claiming_another_user_for_a_real_session_is_401(make_client) -> None:  # type: ignore[no-untyped-def]
    """A token whose ``sub`` does not own the referenced session is refused."""
    alice, bob = make_client(), make_client()
    register(alice, email="alice@example.com")
    bob_id = uuid.UUID(register(bob, email="bob@example.com").json()["id"])
    alice_claims = security.decode_access_token(access_token(alice))
    forged, _ = security.create_access_token(bob_id, alice_claims.session_id)
    set_access_token(alice, forged)

    assert alice.get(f"{AUTH}/me").status_code == 401


def test_session_expired_in_database_is_401(client: TestClient, db: Session) -> None:
    register(client)
    live_session = db.scalar(select(AuthSession))
    assert live_session is not None
    live_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()

    assert client.get(f"{AUTH}/me").status_code == 401


def test_deactivated_user_loses_access_immediately(client: TestClient, db: Session) -> None:
    register(client)
    user = db.scalar(select(User))
    assert user is not None
    user.is_active = False
    db.commit()

    assert client.get(f"{AUTH}/me").status_code == 401


# ------------------------------------------------------------------ logout
def test_logout_revokes_the_session_and_clears_cookies(client: TestClient, db: Session) -> None:
    register(client)
    old_token = access_token(client)

    response = client.post(f"{AUTH}/logout", headers=csrf_headers(client))

    assert response.status_code == 204
    cleared = response.headers.get_list("set-cookie")
    assert any(c.startswith(f"{ACCESS_COOKIE_NAME}=") and "Max-Age=0" in c for c in cleared)
    assert any(c.startswith(f"{CSRF_COOKIE_NAME}=") and "Max-Age=0" in c for c in cleared)
    stored = db.scalar(select(AuthSession))
    assert stored is not None and stored.revoked_at is not None

    # Replaying the old, not-yet-expired token must fail: the session is revoked.
    set_access_token(client, old_token)
    assert client.get(f"{AUTH}/me").status_code == 401


def test_logout_only_ends_the_current_session(make_client) -> None:  # type: ignore[no-untyped-def]
    laptop, phone = make_client(), make_client()
    register(laptop)
    login(phone)

    laptop.post(f"{AUTH}/logout", headers=csrf_headers(laptop))

    assert phone.get(f"{AUTH}/me").status_code == 200


def test_logout_requires_csrf_token(client: TestClient) -> None:
    register(client)

    response = client.post(f"{AUTH}/logout")

    assert response.status_code == 403
    assert client.get(f"{AUTH}/me").status_code == 200  # session untouched


def test_logout_without_session_is_401(client: TestClient) -> None:
    assert client.post(f"{AUTH}/logout").status_code == 401
