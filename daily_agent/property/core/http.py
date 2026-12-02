"""Shared HTTP base: polite, resilient requests to official services.

Every outbound call is rate-limited, retried with exponential backoff + jitter
on timeouts / 5xx / 429, and guarded by a circuit breaker. We never attempt to
bypass WAFs or CAPTCHAs; if an official endpoint refuses, we surface a clean error.
"""

import random
import time

import httpx

from ..core.errors import UpstreamServiceError
from ..core.logging import get_logger
from ..core.ratelimit import CircuitBreaker, CircuitBreakerOpen, RateLimiter

logger = get_logger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ResilientHttpClient:
    """Thin httpx wrapper with retries, rate limit and circuit breaker.

    `transport` may be injected (httpx.MockTransport in tests); `sleep` and
    `random_jitter` too, for deterministic tests.
    """

    def __init__(
        self,
        *,
        service_name: str,
        rate_limiter: RateLimiter,
        breaker: CircuitBreaker,
        timeout_s: float,
        user_agent: str,
        max_retries: int,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
        jitter=random.uniform,
    ) -> None:
        self.service_name = service_name
        self.rate_limiter = rate_limiter
        self.breaker = breaker
        self.max_retries = max(1, max_retries)
        self._sleep = sleep
        self._jitter = jitter
        self._client = httpx.Client(
            timeout=timeout_s,
            headers={
                "User-Agent": user_agent,
                "Accept": "application/json",
                "Accept-Language": "ka, en;q=0.8",
            },
            transport=transport,
            follow_redirects=True,
        )

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Return a successful response or raise UpstreamServiceError."""
        attempts = self.max_retries
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                self.breaker.before_call()
            except CircuitBreakerOpen as exc:
                raise UpstreamServiceError(self.service_name, str(exc)) from exc

            self.rate_limiter.acquire()
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                last_error = exc
                self.breaker.record_failure()
                if attempt == attempts:
                    break
                self._backoff(attempt)
                continue

            if response.status_code in RETRYABLE_STATUS:
                last_error = UpstreamServiceError(
                    self.service_name, f"HTTP {response.status_code}"
                )
                self.breaker.record_failure()
                if attempt == attempts:
                    break
                self._backoff(attempt, hint=response.headers.get("Retry-After"))
                continue

            self.breaker.record_success()
            return response

        raise UpstreamServiceError(
            self.service_name, f"giving up after {attempts} attempts: {last_error}"
        )

    def _backoff(self, attempt: int, hint: str | None = None) -> None:
        if hint is not None:
            try:
                self._sleep(max(0.0, float(hint)))
                return
            except ValueError:
                pass
        # exponential backoff with jitter: 0.5s, 1s, 2s ... capped at 8s
        delay = min(8.0, 0.5 * (2 ** (attempt - 1))) * (0.5 + self._jitter(0.0, 0.5))
        self._sleep(delay)

    def close(self) -> None:
        self._client.close()
