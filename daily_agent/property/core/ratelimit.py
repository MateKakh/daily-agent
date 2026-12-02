"""Client-side politeness: token-bucket rate limiting and a lightweight circuit breaker."""

import threading
import time


class RateLimiter:
    """Thread-safe token bucket. `rate_rps` tokens/second, burst capacity `burst`."""

    def __init__(self, rate_rps: float, burst: int = 5) -> None:
        if rate_rps <= 0:
            raise ValueError("rate_rps must be positive")
        self.rate = rate_rps
        self.capacity = max(1, burst)
        self.tokens = float(self.capacity)
        self.last_refill = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Block until a token is available; return how long we waited."""
        wait_total = 0.0
        while True:
            with self._lock:
                now = time.monotonic()
                self.tokens = min(
                    self.capacity, self.tokens + (now - self.last_refill) * self.rate
                )
                self.last_refill = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return wait_total
                deficit = (1.0 - self.tokens) / self.rate
            time.sleep(min(deficit, 0.25))
            wait_total += min(deficit, 0.25)


class CircuitBreakerOpen(Exception):
    """Raised when the breaker is open — stop hammering a failing dependency."""


class CircuitBreaker:
    """Opens after `threshold` consecutive failures; auto-closes after `cooldown_s`."""

    def __init__(self, threshold: int, cooldown_s: float) -> None:
        self.threshold = max(1, threshold)
        self.cooldown_s = cooldown_s
        self.failures = 0
        self.opened_at: float | None = None
        self._lock = threading.Lock()

    def before_call(self) -> None:
        with self._lock:
            if self.opened_at is not None:
                if time.monotonic() - self.opened_at >= self.cooldown_s:
                    self.opened_at = None  # half-open: allow a probe call
                else:
                    raise CircuitBreakerOpen(
                        f"dependency failing; circuit open for another "
                        f"{self.cooldown_s - (time.monotonic() - self.opened_at):.1f}s"
                    )

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = time.monotonic()
