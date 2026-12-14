"""HTTP client shared by the job providers.

* Fixed timeouts, no redirects, and a cap on response size.
* Retries with exponential back-off for timeouts, connection errors, 429 and
  5xx responses (honouring a short ``Retry-After``).
* A minimum interval between two requests to the same provider.
* Never logs or stores URLs, query strings, or response bodies: Adzuna and
  Jooble carry API keys in the URL.
"""

import json
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.job_sources.base import ProviderError

logger = logging.getLogger(__name__)
# httpx logs every request URL at INFO. Adzuna and Jooble put API keys in the URL, so
# request logging from the HTTP libraries is limited to warnings in every process
# (API, Celery worker, CLI) that imports this module.
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

USER_AGENT = "CareerPilot-JobIngestion/0.4"
_RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
_MAX_RETRY_AFTER_SECONDS = 30.0


def _error_for_status(status: int) -> ProviderError:
    if status in (401, 403):
        return ProviderError("auth_failed", "The provider rejected the credentials or access", retryable=False,
                             status_code=status)
    if status == 404:
        return ProviderError("not_found", "The provider could not find this feed", retryable=False,
                             status_code=status)
    if status == 429:
        return ProviderError("rate_limited", "The provider's rate limit was reached", retryable=True,
                             status_code=status)
    if status >= 500 or status in _RETRYABLE_STATUS:
        return ProviderError("provider_unavailable", f"The provider returned HTTP {status}", retryable=True,
                             status_code=status)
    return ProviderError("request_rejected", f"The provider returned HTTP {status}", retryable=False,
                         status_code=status)


class ProviderHttpClient:
    def __init__(
        self,
        provider_name: str,
        *,
        timeout_seconds: float,
        max_attempts: int,
        min_interval_seconds: float,
        max_response_bytes: int,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.provider_name = provider_name
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds))
        self._max_attempts = max_attempts
        self._min_interval = min_interval_seconds
        self._max_bytes = max_response_bytes
        self._transport = transport
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request: float | None = None
        self.request_count = 0

    def _throttle(self) -> None:
        if self._last_request is not None and self._min_interval > 0:
            wait = self._min_interval - (self._monotonic() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._monotonic()

    def _read_limited(self, response: httpx.Response) -> bytes:
        declared = response.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > self._max_bytes:
            raise ProviderError("response_too_large", "The provider response was too large", retryable=False)
        chunks: list[bytes] = []
        size = 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > self._max_bytes:
                raise ProviderError("response_too_large", "The provider response was too large", retryable=False)
            chunks.append(chunk)
        return b"".join(chunks)

    def _retry_delay(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None:
            header = response.headers.get("retry-after", "")
            if header.strip().isdigit():
                return min(float(header.strip()), _MAX_RETRY_AFTER_SECONDS)
        return float(min(2**attempt, 20))

    def request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """Send one request (with retries) and return the decoded JSON body."""
        request_headers = {"Accept": "application/json", "User-Agent": USER_AGENT, **(headers or {})}
        last_error: ProviderError | None = None
        for attempt in range(1, self._max_attempts + 1):
            self._throttle()
            self.request_count += 1
            response: httpx.Response | None = None
            try:
                with httpx.Client(
                    timeout=self._timeout, transport=self._transport, follow_redirects=False
                ) as client:
                    with client.stream(
                        method, url, params=params, json=json_body, headers=request_headers
                    ) as response:
                        if response.status_code >= 300:
                            if 300 <= response.status_code < 400:
                                raise ProviderError(
                                    "unexpected_redirect", "The provider redirected the request", retryable=False,
                                    status_code=response.status_code,
                                )
                            raise _error_for_status(response.status_code)
                        body = self._read_limited(response)
            except httpx.TimeoutException:
                last_error = ProviderError("timeout", "The provider did not respond in time", retryable=True)
            except httpx.HTTPError as exc:
                # Exception text can contain the URL (and therefore an API key): log the type only.
                logger.warning("Job provider request failed: provider=%s error=%s",
                               self.provider_name, type(exc).__name__)
                last_error = ProviderError("network_error", "The provider could not be reached", retryable=True)
            except ProviderError as exc:
                last_error = exc
            else:
                try:
                    return json.loads(body)
                except (ValueError, UnicodeDecodeError):
                    raise ProviderError(
                        "invalid_response", "The provider returned a response that is not JSON", retryable=False
                    ) from None

            logger.warning(
                "Job provider request error: provider=%s code=%s status=%s attempt=%s/%s",
                self.provider_name, last_error.code, last_error.status_code, attempt, self._max_attempts,
            )
            if not last_error.retryable or attempt == self._max_attempts:
                raise last_error
            self._sleep(self._retry_delay(attempt, response))
        raise last_error or ProviderError("network_error", "The provider could not be reached", retryable=True)
