"""OpenAI-compatible chat completions (OpenAI, Azure-style gateways, vLLM, LM Studio,
Together, Groq, OpenRouter, and others exposing ``POST {base}/chat/completions``)."""

from typing import Any, Literal

import httpx

from app.llm.base import ChatMessage, LLMProviderError
from app.llm.http_provider import HTTPChatProvider


class OpenAICompatibleProvider(HTTPChatProvider):
    provider_name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float,
        api_key: str | None = None,
        json_mode: Literal["json_object", "json_schema", "none"] = "json_object",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            model=model,
            timeout_seconds=timeout_seconds,
            api_key=api_key,
            transport=transport,
        )
        self._json_mode = json_mode

    def complete_json(self, messages: list[ChatMessage], json_schema: dict[str, Any]) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "temperature": 0,
        }
        if self._json_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
        elif self._json_mode == "json_schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "resume_extraction", "schema": json_schema, "strict": False},
            }
        body = self._post("/chat/completions", payload)
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMProviderError("The AI provider returned a malformed response") from None
        if not isinstance(content, str):
            raise LLMProviderError("The AI provider returned no text")
        return content
