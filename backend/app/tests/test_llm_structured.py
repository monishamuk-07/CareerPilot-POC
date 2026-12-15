"""The shared structured-output helper (app.llm.structured), with the fake provider."""

import logging

import pytest
from pydantic import BaseModel

from app.llm.base import LLMProviderError, LLMTimeoutError
from app.llm.structured import StructuredLLM, StructuredOutputError
from app.tests.fakes import FakeLLMProvider

MESSAGES = [{"role": "system", "content": "system"}, {"role": "user", "content": "SECRET resume text"}]


class Answer(BaseModel):
    value: int


def _llm(provider: FakeLLMProvider, sleeps: list[float] | None = None, attempts: int = 3) -> StructuredLLM:
    return StructuredLLM(provider, max_attempts=attempts, sleep=(sleeps.append if sleeps is not None else lambda _s: None),
                         label="Test")


def test_valid_answer_is_returned() -> None:
    assert _llm(FakeLLMProvider({"value": 3})).ask(MESSAGES, Answer) == Answer(value=3)  # type: ignore[arg-type]


def test_invalid_output_is_repaired_without_echoing_inputs() -> None:
    provider = FakeLLMProvider({"value": "not a number"}, {"value": 4})
    assert _llm(provider).ask(MESSAGES, Answer).value == 4  # type: ignore[arg-type]
    repair = provider.calls[1]
    assert [message["role"] for message in repair] == ["system", "user", "assistant", "user"]
    assert "value:" in repair[3]["content"] and "not a number" not in repair[3]["content"]


def test_check_can_reject_a_schema_valid_answer() -> None:
    provider = FakeLLMProvider({"value": -1}, {"value": 2})
    answer = _llm(provider).ask(MESSAGES, Answer, check=lambda a: "value must be positive" if a.value < 0 else None)  # type: ignore[arg-type]
    assert answer.value == 2
    assert "value must be positive" in provider.calls[1][3]["content"]


@pytest.mark.parametrize(
    ("answers", "code"),
    [
        (["x", "y", "z"], "llm_invalid_output"),
        ([LLMTimeoutError("slow")] * 3, "llm_timeout"),
        ([LLMProviderError("down", status_code=503)] * 3, "llm_unavailable"),
    ],
)
def test_failure_codes(answers: list[object], code: str) -> None:
    with pytest.raises(StructuredOutputError) as error:
        _llm(FakeLLMProvider(*answers)).ask(MESSAGES, Answer)  # type: ignore[arg-type]
    assert error.value.code == code


def test_non_retryable_errors_stop_immediately() -> None:
    provider = FakeLLMProvider(LLMProviderError("bad key", status_code=401, retryable=False), {"value": 1})
    with pytest.raises(StructuredOutputError):
        _llm(provider).ask(MESSAGES, Answer)  # type: ignore[arg-type]
    assert len(provider.calls) == 1


def test_backoff_only_between_provider_failures() -> None:
    sleeps: list[float] = []
    _llm(FakeLLMProvider(LLMTimeoutError("slow"), "bad json", {"value": 1}), sleeps).ask(MESSAGES, Answer)  # type: ignore[arg-type]
    assert sleeps == [2.0]


def test_logs_never_contain_prompts_or_answers(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(StructuredOutputError):
        _llm(FakeLLMProvider("SECRET answer", "SECRET answer", "SECRET answer")).ask(MESSAGES, Answer)  # type: ignore[arg-type]
    assert caplog.records and all("SECRET" not in record.getMessage() for record in caplog.records)


def test_answers_rejected_by_the_check_fail_as_ungrounded() -> None:
    provider = FakeLLMProvider({"value": -1}, {"value": -2})
    with pytest.raises(StructuredOutputError) as error:
        _llm(provider, attempts=2).ask(MESSAGES, Answer, check=lambda a: "negative")  # type: ignore[arg-type]
    assert error.value.code == "llm_ungrounded"
