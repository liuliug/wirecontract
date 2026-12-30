"""Deterministic virtual clock and monotonic wall clock implementations."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now_ms(self) -> int: ...

    def wait_until(self, deadline_ms: int) -> None: ...


class VirtualClock:
    """Logical millisecond clock that jumps directly to scheduled deadlines."""

    def __init__(self, start_ms: int = 0) -> None:
        self._now_ms = start_ms

    def now_ms(self) -> int:
        return self._now_ms

    def advance_to(self, target_ms: int) -> None:
        if target_ms > self._now_ms:
            self._now_ms = target_ms

    def wait_until(self, deadline_ms: int) -> None:
        self.advance_to(deadline_ms)


class MonotonicClock:
    """Real-time monotonic clock used for physical serial hardware runs."""

    def __init__(self) -> None:
        self._origin_ns = time.monotonic_ns()

    def now_ms(self) -> int:
        return (time.monotonic_ns() - self._origin_ns) // 1_000_000

    def wait_until(self, deadline_ms: int) -> None:
        remaining_ms = deadline_ms - self.now_ms()
        if remaining_ms > 0:
            time.sleep(remaining_ms / 1000.0)
