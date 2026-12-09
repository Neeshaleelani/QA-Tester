"""Per-host rate limiting, so the testers cannot overload the system under test."""

import threading
import time
from collections.abc import Callable


class RateLimiter:
    """Enforces a minimum interval between calls to the same host.

    Each caller reserves the next free time slot under a lock, then sleeps outside
    it, so parallel testers are spaced out instead of firing together.
    Clock and sleep are injectable so tests run instantly and deterministically.
    """

    def __init__(
        self,
        min_interval_s: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._min_interval_s = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()

    def acquire(self, host: str) -> float:
        """Block until a call to ``host`` is allowed. Returns seconds waited."""
        with self._lock:
            now = self._clock()
            slot = max(now, self._next_slot.get(host, now))
            self._next_slot[host] = slot + self._min_interval_s
        wait = slot - now
        if wait > 0:
            self._sleep(wait)
        return max(wait, 0.0)
