"""Ask a provider for one JSON object that validates against a Pydantic model.

Shared by the ATS analyzer and the application copilot. Retries timeouts and
retryable provider errors with exponential backoff; on invalid output it sends
one repair message per attempt that lists the validation errors (never the
input values). Prompts and answers are never logged: log lines carry the
caller's label, the attempt number and a status code only.
"""

import logging
import time
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.base import ChatMessage, LLMProvider, LLMProviderError, LLMTimeoutError
from app.services.ai_extraction import InvalidModelOutput, parse_model_json

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
MAX_REPAIR_ECHO_CHARS = 4_000
MAX_BACKOFF_SECONDS = 10.0


class StructuredOutputError(Exception):
    """No valid answer after every attempt.

    ``code`` is llm_timeout, llm_unavailable, llm_invalid_output (not schema-valid JSON) or llm_ungrounded
    (schema-valid, but rejected by the caller's ``check`` on the last attempt).
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def validation_issues(exc: ValidationError | InvalidModelOutput) -> str:
    """Field locations and messages, without the offending input values."""
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '(root)'}: {error['msg']}"
            for error in exc.errors(include_input=False)[:10]
        )
    return str(exc)


class StructuredLLM:
    def __init__(
        self,
        provider: LLMProvider,
        *,
        max_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        label: str = "LLM",
    ) -> None:
        self._provider = provider
        self._max_attempts = max(1, max_attempts)
        self._sleep = sleep
        self._label = label

    def ask(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        check: Callable[[T], str | None] | None = None,
    ) -> T:
        """Return a validated ``schema`` instance or raise ``StructuredOutputError``.

        ``check`` may reject a schema-valid answer: it returns a short reason (sent back to the model in the
        repair message, so it must not contain private data) or None to accept the answer.
        """
        code = "llm_unavailable"
        json_schema = schema.model_json_schema()
        for attempt in range(1, self._max_attempts + 1):
            try:
                raw = self._provider.complete_json(messages, json_schema)
            except LLMTimeoutError:
                code = "llm_timeout"
                logger.warning("%s attempt %s/%s timed out", self._label, attempt, self._max_attempts)
                self._backoff(attempt)
                continue
            except LLMProviderError as exc:
                code = "llm_unavailable"
                logger.warning("%s attempt %s/%s failed: status=%s", self._label, attempt, self._max_attempts,
                               exc.status_code)
                if not exc.retryable:
                    break
                self._backoff(attempt)
                continue
            try:
                answer = schema.model_validate(parse_model_json(raw))
            except (InvalidModelOutput, ValidationError) as exc:
                issues, code = validation_issues(exc), "llm_invalid_output"
            else:
                issues = check(answer) if check else None
                if issues is None:
                    return answer
                code = "llm_ungrounded"
            logger.warning("%s attempt %s/%s returned invalid output", self._label, attempt, self._max_attempts)
            messages = [
                *messages[:2],
                {"role": "assistant", "content": raw[:MAX_REPAIR_ECHO_CHARS]},
                {"role": "user", "content": f"That answer was rejected ({issues}). Return only one corrected "
                                            "JSON object that follows the schema."},
            ]
        raise StructuredOutputError(code)

    def _backoff(self, attempt: int) -> None:
        if attempt < self._max_attempts:
            self._sleep(min(2.0**attempt, MAX_BACKOFF_SECONDS))
