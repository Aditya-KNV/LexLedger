"""A minimal thread-safe circuit breaker."""

import threading
import time
from collections.abc import Callable


class CircuitOpen(RuntimeError):
    pass


class CircuitBreaker:
    """Opens after ``threshold`` consecutive failures; after ``reset_after`` seconds one
    trial call is let through, and its result closes or re-opens the circuit."""

    def __init__(
        self,
        threshold: int = 3,
        reset_after: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold = threshold
        self.reset_after = reset_after
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_running = False

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None

    def call(self, function: Callable):
        with self._lock:
            if self._opened_at is not None:
                if self._trial_running or self._clock() - self._opened_at < self.reset_after:
                    raise CircuitOpen("circuit is open")
                self._trial_running = True
        try:
            result = function()
        except Exception:
            with self._lock:
                self._failures += 1
                if self._trial_running or self._failures >= self.threshold:
                    self._opened_at = self._clock()
                self._trial_running = False
            raise
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._trial_running = False
        return result
