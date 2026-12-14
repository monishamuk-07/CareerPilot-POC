"""Build the configured provider from settings."""

from app.core.config import Settings, get_settings
from app.llm.base import LLMProvider
from app.llm.ollama import OllamaProvider
from app.llm.openai_compatible import OpenAICompatibleProvider


def build_llm_provider(settings: Settings) -> LLMProvider | None:
    """Return a provider for ``settings``, or None when AI extraction is disabled."""
    if settings.llm_provider == "disabled":
        return None
    assert settings.llm_base_url is not None and settings.llm_model is not None  # checked by Settings
    api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            api_key=api_key,
            json_mode=settings.llm_json_mode,
        )
    return OllamaProvider(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
        api_key=api_key,
    )


def get_llm_provider() -> LLMProvider | None:
    """Provider for the current process settings."""
    return build_llm_provider(get_settings())
