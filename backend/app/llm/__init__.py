"""LLM provider abstraction.

Services talk to ``LLMProvider`` only. Provider-specific request formats,
authentication, and error mapping stay inside this package, and API keys never
leave the server.
"""

from app.llm.base import (
    ChatMessage,
    LLMError,
    LLMNotConfiguredError,
    LLMProvider,
    LLMProviderError,
    LLMTimeoutError,
)
from app.llm.factory import build_llm_provider, get_llm_provider

__all__ = [
    "ChatMessage",
    "LLMError",
    "LLMNotConfiguredError",
    "LLMProvider",
    "LLMProviderError",
    "LLMTimeoutError",
    "build_llm_provider",
    "get_llm_provider",
]
