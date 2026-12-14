"""Provider interface and error types."""

from typing import Any, Literal, Protocol, TypedDict


class ChatMessage(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMError(Exception):
    """Base class for provider failures. Messages never contain secrets or prompts."""


class LLMNotConfiguredError(LLMError):
    """No provider is configured (LLM_PROVIDER=disabled)."""


class LLMTimeoutError(LLMError):
    """The provider did not answer within the configured timeout."""


class LLMProviderError(LLMError):
    """The provider was unreachable or returned an error response."""

    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = True) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class LLMProvider(Protocol):
    """A chat model that can be asked for a JSON object."""

    provider_name: str
    model: str

    def complete_json(self, messages: list[ChatMessage], json_schema: dict[str, Any]) -> str:
        """Return the model's raw text answer, which should be one JSON object.

        Raises ``LLMTimeoutError`` or ``LLMProviderError``. The caller validates
        the content; providers do not interpret it.
        """
        ...
