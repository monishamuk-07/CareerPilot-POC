"""Shared HTTP handling for JSON-over-HTTP chat providers."""

import logging
from typing import Any

import httpx

from app.llm.base import LLMProviderError, LLMTimeoutError

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class HTTPChatProvider:
    """Posts JSON to one endpoint and maps transport errors to LLM errors."""

    provider_name = "http"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self.model = model
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds))
        self._api_key = api_key
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            with httpx.Client(
                timeout=self._timeout, transport=self._transport, follow_redirects=False
            ) as client:
                response = client.post(f"{self._base_url}{path}", json=payload, headers=self._headers())
        except httpx.TimeoutException:
            logger.warning("LLM request timed out: provider=%s", self.provider_name)
            raise LLMTimeoutError("The AI provider did not respond in time") from None
        except httpx.HTTPError as exc:
            # Exception text can include the URL; log the type only.
            logger.warning("LLM request failed: provider=%s error=%s", self.provider_name, type(exc).__name__)
            raise LLMProviderError("The AI provider could not be reached") from None

        if response.status_code >= 400:
            # The response body may echo the prompt (resume text): never log or return it.
            logger.warning(
                "LLM provider returned an error: provider=%s status=%s",
                self.provider_name,
                response.status_code,
            )
            raise LLMProviderError(
                f"The AI provider returned HTTP {response.status_code}",
                status_code=response.status_code,
                retryable=response.status_code in _RETRYABLE_STATUS,
            )
        try:
            body = response.json()
        except ValueError:
            raise LLMProviderError("The AI provider returned a malformed response") from None
        if not isinstance(body, dict):
            raise LLMProviderError("The AI provider returned a malformed response")
        return body
