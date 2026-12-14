"""API tests for profile updates, CSRF enforcement, and per-user data isolation."""

from fastapi.testclient import TestClient

from app.api.cookies import CSRF_HEADER_NAME
from app.tests.helpers import AUTH, STRONG_PASSWORD, USERS, csrf_headers, login, register


# ------------------------------------------------------------------ profile update
def test_update_full_name(client: TestClient) -> None:
    created = register(client).json()

    response = client.patch(
        f"{USERS}/me", json={"full_name": "  Augusta  Ada King "}, headers=csrf_headers(client)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["full_name"] == "Augusta Ada King"
    assert body["id"] == created["id"]
    assert "hashed_password" not in body
    assert client.get(f"{AUTH}/me").json()["full_name"] == "Augusta Ada King"


def test_update_email_with_current_password(client: TestClient) -> None:
    register(client)

    response = client.patch(
        f"{USERS}/me",
        json={"email": "Countess@Example.com", "current_password": STRONG_PASSWORD},
        headers=csrf_headers(client),
    )

    assert response.status_code == 200
    assert response.json()["email"] == "countess@example.com"
    client.cookies.clear()
    assert login(client, email="countess@example.com").status_code == 200


def test_update_email_without_current_password_is_400(client: TestClient) -> None:
    register(client)

    response = client.patch(
        f"{USERS}/me", json={"email": "new@example.com"}, headers=csrf_headers(client)
    )

    assert response.status_code == 400


def test_update_email_with_wrong_current_password_is_403(client: TestClient) -> None:
    register(client)

    response = client.patch(
        f"{USERS}/me",
        json={"email": "new@example.com", "current_password": "Not-my-password-1"},
        headers=csrf_headers(client),
    )

    assert response.status_code == 403
    assert client.get(f"{AUTH}/me").json()["email"] == "ada@example.com"


def test_update_email_to_one_already_taken_is_409(make_client) -> None:  # type: ignore[no-untyped-def]
    alice, bob = make_client(), make_client()
    register(alice, email="alice@example.com")
    register(bob, email="bob@example.com")

    response = bob.patch(
        f"{USERS}/me",
        json={"email": "ALICE@example.com", "current_password": STRONG_PASSWORD},
        headers=csrf_headers(bob),
    )

    assert response.status_code == 409


def test_empty_update_is_rejected(client: TestClient) -> None:
    register(client)

    response = client.patch(f"{USERS}/me", json={}, headers=csrf_headers(client))

    assert response.status_code == 422


def test_protected_fields_cannot_be_updated(client: TestClient) -> None:
    register(client)

    for field, value in (
        ("is_active", False),
        ("hashed_password", "x"),
        ("id", "00000000-0000-0000-0000-000000000000"),
    ):
        response = client.patch(
            f"{USERS}/me", json={"full_name": "Ada", field: value}, headers=csrf_headers(client)
        )
        assert response.status_code == 422, field


def test_update_without_authentication_is_401(client: TestClient) -> None:
    response = client.patch(f"{USERS}/me", json={"full_name": "Mallory"})

    assert response.status_code == 401


def test_update_without_csrf_token_is_403(client: TestClient) -> None:
    register(client)

    response = client.patch(f"{USERS}/me", json={"full_name": "Mallory"})

    assert response.status_code == 403
    assert client.get(f"{AUTH}/me").json()["full_name"] == "Ada Lovelace"


def test_update_with_wrong_csrf_token_is_403(client: TestClient) -> None:
    register(client)

    response = client.patch(
        f"{USERS}/me", json={"full_name": "Mallory"}, headers={CSRF_HEADER_NAME: "0" * 64}
    )

    assert response.status_code == 403


# ------------------------------------------------------------------ isolation
def test_users_only_see_and_change_their_own_profile(make_client) -> None:  # type: ignore[no-untyped-def]
    alice, bob = make_client(), make_client()
    alice_profile = register(alice, email="alice@example.com", full_name="Alice").json()
    bob_profile = register(bob, email="bob@example.com", full_name="Bob").json()

    assert alice.get(f"{AUTH}/me").json()["id"] == alice_profile["id"]
    assert bob.get(f"{AUTH}/me").json()["id"] == bob_profile["id"]

    # Alice tries to target Bob by sending his id: the field is rejected outright.
    attempt = alice.patch(
        f"{USERS}/me",
        json={"id": bob_profile["id"], "full_name": "Hacked"},
        headers=csrf_headers(alice),
    )
    assert attempt.status_code == 422

    # A legitimate update by Alice changes only Alice.
    alice.patch(f"{USERS}/me", json={"full_name": "Alice B."}, headers=csrf_headers(alice))
    assert bob.get(f"{AUTH}/me").json()["full_name"] == "Bob"
    assert alice.get(f"{AUTH}/me").json()["full_name"] == "Alice B."


def test_csrf_token_from_another_session_is_rejected(make_client) -> None:  # type: ignore[no-untyped-def]
    alice, bob = make_client(), make_client()
    register(alice, email="alice@example.com")
    register(bob, email="bob@example.com")

    response = alice.patch(
        f"{USERS}/me", json={"full_name": "Mallory"}, headers=csrf_headers(bob)
    )

    assert response.status_code == 403
