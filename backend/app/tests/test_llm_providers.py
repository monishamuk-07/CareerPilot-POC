"""HTTP-level tests for the LLM providers, using httpx.MockTransport (no network)."""

import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.llm.base import LLMProviderError, LLMTimeoutError
from app.llm.factory import build_llm_provider
from app.llm.ollama import OllamaProvider
from app.llm.openai_compatible import OpenAICompatibleProvider

SECRET = "sk-test-secret-value-never-logged"
MESSAGES: list[Any] = [{"role": "user", "content": "resume text"}]
SCHEMA = {"type": "object"}


def _openai(handler: Any, **kwargs: Any) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        base_url="https://llm.example.test/v1/",
        model="test-model",
        timeout_seconds=5,
        api_key=SECRET,
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def test_openai_compatible_sends_json_mode_and_returns_content() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"full_name": null}'}}]})

    content = _openai(handler).complete_json(MESSAGES, SCHEMA)

    assert content == '{"full_name": null}'
    assert seen["url"] == "https://llm.example.test/v1/chat/completions"
    assert seen["auth"] == f"Bearer {SECRET}"
    assert seen["body"]["temperature"] == 0
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_openai_compatible_json_schema_mode() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["schema"] == SCHEMA
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    assert _openai(handler, json_mode="json_schema").complete_json(MESSAGES, SCHEMA) == "{}"


def test_no_authorization_header_without_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"message": {"content": "{}"}})

    provider = OllamaProvider(
        base_url="http://localhost:11434", model="llama3.1", timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )
    assert provider.complete_json(MESSAGES, SCHEMA) == "{}"


def test_ollama_sends_schema_as_format_without_streaming() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        body = json.loads(request.content)
        assert body["stream"] is False
        assert body["format"] == SCHEMA
        assert body["options"]["temperature"] == 0
        return httpx.Response(200, json={"message": {"role": "assistant", "content": '{"a": 1}'}})

    provider = OllamaProvider(
        base_url="http://localhost:11434/", model="llama3.1", timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )
    assert provider.complete_json(MESSAGES, SCHEMA) == '{"a": 1}'


def test_timeout_is_mapped_to_llm_timeout_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(LLMTimeoutError):
        _openai(handler).complete_json(MESSAGES, SCHEMA)


def test_connection_error_is_a_retryable_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMProviderError) as caught:
        _openai(handler).complete_json(MESSAGES, SCHEMA)
    assert caught.value.retryable is True


@pytest.mark.parametrize(("status", "retryable"), [(500, True), (503, True), (429, True), (401, False), (404, False)])
def test_http_errors_are_classified_and_never_echo_body_or_key(status: int, retryable: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": f"bad key {SECRET} for resume text"})

    with pytest.raises(LLMProviderError) as caught:
        _openai(handler).complete_json(MESSAGES, SCHEMA)
    assert caught.value.status_code == status
    assert caught.value.retryable is retryable
    assert SECRET not in str(caught.value)
    assert "resume text" not in str(caught.value)


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", json.dumps({"choices": []}).encode(), json.dumps({"choices": [{"message": {"content": None}}]}).encode()],
)
def test_malformed_provider_responses_raise_provider_error(body: bytes) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    with pytest.raises(LLMProviderError):
        _openai(handler).complete_json(MESSAGES, SCHEMA)


# ------------------------------------------------------------------ configuration
def _settings(**overrides: Any) -> Settings:
    return Settings(database_url="sqlite://", jwt_secret_key="x" * 32, **overrides)


def test_disabled_provider_builds_nothing() -> None:
    assert build_llm_provider(_settings(llm_provider="disabled")) is None


def test_ollama_defaults_to_local_url() -> None:
    provider = build_llm_provider(_settings(llm_provider="ollama", llm_model="llama3.1:8b"))
    assert isinstance(provider, OllamaProvider)
    assert provider.model == "llama3.1:8b"


def test_openai_compatible_requires_base_url_and_model() -> None:
    with pytest.raises(ValidationError):
        _settings(llm_provider="openai_compatible", llm_model="gpt-x")
    with pytest.raises(ValidationError):
        _settings(llm_provider="openai_compatible", llm_base_url="https://api.example.test/v1")
    with pytest.raises(ValidationError):
        _settings(llm_provider="openai_compatible", llm_base_url="ftp://x", llm_model="m")


def test_api_key_is_a_secret_and_not_in_settings_repr() -> None:
    settings = _settings(
        llm_provider="openai_compatible",
        llm_base_url="https://api.example.test/v1",
        llm_model="model",
        llm_api_key=SECRET,
    )
    assert SECRET not in repr(settings)
    assert isinstance(build_llm_provider(settings), OpenAICompatibleProvider)


def test_blank_env_values_count_as_unset() -> None:
    settings = _settings(llm_provider="disabled", llm_api_key="", llm_base_url="  ")
    assert settings.llm_api_key is None and settings.llm_base_url is None
