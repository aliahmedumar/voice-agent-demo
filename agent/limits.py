"""Keeps a public demo from burning through its free quota."""

import time
from collections import defaultdict, deque
from collections.abc import Callable

HOUR, DAY = 3600, 86400


class CallLimiter:
    def __init__(
        self,
        *,
        concurrent: int,
        per_visitor_per_hour: int,
        per_day: int,
        now: Callable[[], float] = time.monotonic,
    ):
        self._concurrent = concurrent
        self._per_visitor = per_visitor_per_hour
        self._per_day = per_day
        self._now = now
        self._active = 0
        self._all: deque[float] = deque()
        self._by_visitor: dict[str, deque[float]] = defaultdict(deque)

    def acquire(self, visitor: str) -> str | None:
        """Start a call. Returns why not, or None when the call may go ahead."""
        now = self._now()
        self._forget_before(now)
        if self._active >= self._concurrent:
            return "All lines are busy right now. Try again in a few minutes."
        if len(self._all) >= self._per_day:
            return "The demo has used its calls for today. Please come back tomorrow."
        if len(self._by_visitor.get(visitor, ())) >= self._per_visitor:
            return "You have reached the hourly limit for this demo. Try again later."
        self._active += 1
        self._all.append(now)
        self._by_visitor[visitor].append(now)
        return None

    def release(self) -> None:
        self._active -= 1

    def _forget_before(self, now: float) -> None:
        while self._all and self._all[0] <= now - DAY:
            self._all.popleft()
        for visitor, calls in list(self._by_visitor.items()):
            while calls and calls[0] <= now - HOUR:
                calls.popleft()
            if not calls:
                del self._by_visitor[visitor]
