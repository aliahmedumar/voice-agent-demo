from agent.limits import CallLimiter


def make(**overrides):
    clock = {"now": 0.0}
    settings = {"concurrent": 2, "per_visitor_per_hour": 3, "per_day": 5, **overrides}
    return CallLimiter(**settings, now=lambda: clock["now"]), clock


def test_concurrent_calls():
    limiter, _ = make()
    assert limiter.acquire("a") is None
    assert limiter.acquire("b") is None
    assert "busy" in limiter.acquire("c")
    limiter.release()
    assert limiter.acquire("c") is None


def test_each_visitor_has_an_hourly_limit():
    limiter, clock = make()
    for _ in range(3):
        assert limiter.acquire("a") is None
        limiter.release()
    assert "hourly" in limiter.acquire("a")
    assert limiter.acquire("b") is None
    limiter.release()
    clock["now"] = 3601
    assert limiter.acquire("a") is None


def test_daily_limit_resets():
    limiter, clock = make()
    for i in range(5):
        assert limiter.acquire(f"visitor-{i}") is None
        limiter.release()
    assert "today" in limiter.acquire("late")
    clock["now"] = 86401
    assert limiter.acquire("late") is None
