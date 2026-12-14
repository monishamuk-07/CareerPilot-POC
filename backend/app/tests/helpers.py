"""Small helpers shared by the API tests."""

from typing import Any

from fastapi.testclient import TestClient

from app.api.cookies import ACCESS_COOKIE_NAME, CSRF_COOKIE_NAME, CSRF_HEADER_NAME

STRONG_PASSWORD = "Correct-horse-42"
AUTH = "/api/v1/auth"
USERS = "/api/v1/users"


def register(
    client: TestClient,
    email: str = "ada@example.com",
    password: str = STRONG_PASSWORD,
    full_name: str = "Ada Lovelace",
) -> Any:
    """Register through the public API and return the response."""
    return client.post(
        f"{AUTH}/register",
        json={"full_name": full_name, "email": email, "password": password},
    )


def login(client: TestClient, email: str = "ada@example.com", password: str = STRONG_PASSWORD) -> Any:
    return client.post(f"{AUTH}/login", json={"email": email, "password": password})


def csrf_headers(client: TestClient) -> dict[str, str]:
    """Echo the CSRF cookie in the header, exactly as the frontend does."""
    token = client.cookies.get(CSRF_COOKIE_NAME)
    assert token, "expected a CSRF cookie after signing in"
    return {CSRF_HEADER_NAME: token}


def access_token(client: TestClient) -> str:
    token = client.cookies.get(ACCESS_COOKIE_NAME)
    assert token, "expected an access cookie after signing in"
    return token


def set_access_token(client: TestClient, token: str) -> None:
    """Replace the client's access cookie (used to replay or forge tokens)."""
    client.cookies.delete(ACCESS_COOKIE_NAME)
    client.cookies.set(ACCESS_COOKIE_NAME, token)
