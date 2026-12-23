from app.services.circuit_breaker import CircuitBreaker, CircuitState


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make(threshold: int = 3) -> tuple[CircuitBreaker, FakeClock]:
    clock = FakeClock()
    return CircuitBreaker(threshold, reset_timeout_seconds=30, clock=clock), clock


def test_opens_after_threshold() -> None:
    breaker, _ = make()
    for _ in range(3):
        assert breaker.allow_request()
        breaker.record_failure()
    assert breaker.state is CircuitState.OPEN
    assert not breaker.allow_request()


def test_success_resets_failure_count() -> None:
    breaker, _ = make()
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert breaker.state is CircuitState.CLOSED


def test_half_open_allows_single_probe_then_closes() -> None:
    breaker, clock = make(threshold=1)
    breaker.record_failure()
    clock.now = 30
    assert breaker.state is CircuitState.HALF_OPEN
    assert breaker.allow_request()
    assert not breaker.allow_request()  # only one probe in flight
    breaker.record_success()
    assert breaker.state is CircuitState.CLOSED


def test_failed_probe_reopens() -> None:
    breaker, clock = make(threshold=1)
    breaker.record_failure()
    clock.now = 30
    assert breaker.allow_request()
    breaker.record_failure()
    assert breaker.state is CircuitState.OPEN
    clock.now = 45
    assert not breaker.allow_request()
