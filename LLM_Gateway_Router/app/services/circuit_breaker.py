"""Per-model circuit breaker (closed -> open -> half-open -> closed)."""

import time
from collections.abc import Callable
from enum import StrEnum


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Skips a model after repeated failures, then lets a single probe through.

    No ``await`` happens inside these methods, so state changes are atomic on the event loop.
    """

    def __init__(
        self,
        failure_threshold: int,
        reset_timeout_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._reset = reset_timeout_seconds
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._probe_in_flight = False

    @property
    def state(self) -> CircuitState:
        if self._state is CircuitState.OPEN and self._clock() - self._opened_at >= self._reset:
            return CircuitState.HALF_OPEN
        return self._state

    def allow_request(self) -> bool:
        if self._state is CircuitState.CLOSED:
            return True
        if self._state is CircuitState.OPEN:
            if self._clock() - self._opened_at < self._reset:
                return False
            self._state = CircuitState.HALF_OPEN
            self._probe_in_flight = False
        if self._probe_in_flight:
            return False
        self._probe_in_flight = True
        return True

    def record_success(self) -> None:
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._probe_in_flight = False

    def record_failure(self) -> None:
        self._probe_in_flight = False
        if self._state is CircuitState.HALF_OPEN:
            self._trip()
            return
        self._failures += 1
        if self._failures >= self._threshold:
            self._trip()

    def snapshot(self) -> dict[str, str | int]:
        return {"state": self.state.value, "consecutive_failures": self._failures}

    def _trip(self) -> None:
        self._state = CircuitState.OPEN
        self._opened_at = self._clock()


class BreakerRegistry:
    """Lazily creates one breaker per model name."""

    def __init__(
        self,
        failure_threshold: int,
        reset_timeout_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._reset = reset_timeout_seconds
        self._clock = clock
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(self, model: str) -> CircuitBreaker:
        if model not in self._breakers:
            self._breakers[model] = CircuitBreaker(self._threshold, self._reset, self._clock)
        return self._breakers[model]

    def snapshot(self) -> dict[str, dict[str, str | int]]:
        return {model: breaker.snapshot() for model, breaker in self._breakers.items()}
