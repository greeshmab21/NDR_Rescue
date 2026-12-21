"""Per-API-key sliding-window rate limiter.

The TMS allows 30 requests per minute per key and answers 429 with Retry-After
when exceeded. We stay a little under the limit (default 25/min) and also honour
any Retry-After the server sends, so one key never trips the limit twice.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable


class RateLimitTimeout(Exception):
    """Raised when waiting for a slot would exceed the caller's budget."""


class SlidingWindowLimiter:
    def __init__(
        self,
        max_calls: int = 25,
        window_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.max_calls = max_calls
        self.window_s = window_s
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._blocked_until = 0.0
        self._lock = threading.Lock()

    def _wait_needed(self, now: float) -> float:
        while self._calls and now - self._calls[0] >= self.window_s:
            self._calls.popleft()
        wait = max(0.0, self._blocked_until - now)
        if len(self._calls) >= self.max_calls:
            wait = max(wait, self._calls[0] + self.window_s - now)
        return wait

    def acquire(self, max_wait_s: float | None = None) -> float:
        """Block until a call is allowed. Returns seconds waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = self._clock()
                wait = self._wait_needed(now)
                if wait <= 0:
                    self._calls.append(now)
                    return waited
            if max_wait_s is not None and waited + wait > max_wait_s:
                raise RateLimitTimeout(f"need to wait {wait:.1f}s, budget left {max_wait_s - waited:.1f}s")
            self._sleep(wait)
            waited += wait

    def block_for(self, seconds: float) -> None:
        """Server said Retry-After: stop sending on this key until then."""
        with self._lock:
            self._blocked_until = max(self._blocked_until, self._clock() + seconds)


_registry: dict[str, SlidingWindowLimiter] = {}
_registry_lock = threading.Lock()


def limiter_for(api_key: str, **kwargs) -> SlidingWindowLimiter:
    """One shared limiter per API key across the whole process."""
    with _registry_lock:
        lim = _registry.get(api_key)
        if lim is None:
            lim = _registry[api_key] = SlidingWindowLimiter(**kwargs)
        return lim
