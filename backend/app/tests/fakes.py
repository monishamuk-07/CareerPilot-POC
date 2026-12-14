"""Test doubles. No test ever calls a real LLM provider."""

import json
from typing import Any

from app.llm.base import ChatMessage


class FakeLLMProvider:
    """Returns queued answers in order. An answer may be a dict (sent as JSON),
    a raw string, or an exception instance to raise."""

    provider_name = "fake"
    model = "fake-model"

    def __init__(self, *responses: Any) -> None:
        self.responses: list[Any] = list(responses)
        self.calls: list[list[ChatMessage]] = []

    def queue(self, *responses: Any) -> "FakeLLMProvider":
        self.responses.extend(responses)
        return self

    def complete_json(self, messages: list[ChatMessage], json_schema: dict[str, Any]) -> str:
        self.calls.append([dict(message) for message in messages])  # type: ignore[misc]
        if not self.responses:
            raise AssertionError("The fake LLM was called more times than answers were queued")
        answer = self.responses.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    @property
    def sent_text(self) -> str:
        """Everything sent to the provider, for privacy assertions."""
        return "\n".join(message["content"] for call in self.calls for message in call)


class LLMSwitch:
    """Holds the provider a runtime should use; ``None`` means AI is not configured."""

    def __init__(self, provider: FakeLLMProvider | None = None) -> None:
        self.provider = provider

    def install(self, *responses: Any) -> FakeLLMProvider:
        self.provider = FakeLLMProvider(*responses)
        return self.provider
