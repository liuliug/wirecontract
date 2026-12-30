"""Unit tests for VirtualClock."""

from __future__ import annotations

from wirecontract.clock import VirtualClock


def test_virtual_clock_advances_monotonically_without_sleeping() -> None:
    clock = VirtualClock()
    assert clock.now_ms() == 0
    clock.wait_until(50)
    assert clock.now_ms() == 50
    clock.wait_until(30)
    assert clock.now_ms() == 50
