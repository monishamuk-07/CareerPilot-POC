"""Ollama local models through ``POST {base}/api/chat``.

Ollama 0.5+ accepts a JSON schema in ``format`` and constrains the output to it.
"""

from typing import Any

from app.llm.base import ChatMessage, LLMProviderError
from app.llm.http_provider import HTTPChatProvider


class OllamaProvider(HTTPChatProvider):
    provider_name = "ollama"

    def complete_json(self, messages: list[ChatMessage], json_schema: dict[str, Any]) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
            "format": json_schema,
            "options": {"temperature": 0},
        }
        body = self._post("/api/chat", payload)
        try:
            content = body["message"]["content"]
        except (KeyError, TypeError):
            raise LLMProviderError("The AI provider returned a malformed response") from None
        if not isinstance(content, str):
            raise LLMProviderError("The AI provider returned no text")
        return content
