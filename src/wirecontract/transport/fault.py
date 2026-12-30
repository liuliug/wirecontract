"""Deterministic raw-chunk fault injection transport wrapper."""

from __future__ import annotations

import heapq

from wirecontract.clock import Clock, VirtualClock
from wirecontract.faults import FaultEvent, apply_fault_rules
from wirecontract.models import FaultRule
from wirecontract.transport.base import Transport


class FaultInjectingTransport:
    """Wraps a deterministic Transport and injects raw-byte faults using a heapq scheduler."""

    def __init__(self, inner: Transport, rules: tuple[FaultRule, ...]) -> None:
        self._inner = inner
        self._rules = rules
        self._tx_count = 0
        self._rx_count = 0
        self._order = 0
        self._tx_queue: list[tuple[int, int, bytes]] = []
        self._rx_queue: list[tuple[int, int, bytes]] = []
        self._events: list[FaultEvent] = []
        self._triggered_indices: set[int] = set()

    @property
    def clock(self) -> Clock:
        return self._inner.clock

    @property
    def events(self) -> tuple[FaultEvent, ...]:
        return tuple(self._events)

    @property
    def triggered_rule_indices(self) -> frozenset[int]:
        return frozenset(self._triggered_indices)

    def drain_events(self) -> list[FaultEvent]:
        pending = list(self._events)
        self._events.clear()
        return pending

    def open(self) -> None:
        self._tx_count = 0
        self._rx_count = 0
        self._tx_queue.clear()
        self._rx_queue.clear()
        self._events.clear()
        self._triggered_indices.clear()
        self._inner.open()

    def send(self, data: bytes) -> None:
        now_ms = self._inner.clock.now_ms()
        self._tx_count += 1
        chunks, fired = apply_fault_rules("tx", self._tx_count, data, now_ms, self._rules)
        self._record_events(fired)
        for chunk in chunks:
            if chunk.due_ms <= now_ms:
                self._inner.send(chunk.data)
            else:
                self._push_tx(chunk.due_ms, chunk.data)

    def recv(self, deadline_ms: int) -> bytes | None:
        while True:
            # First flush any due TX events scheduled before or at current time.
            self._flush_due_tx(self._inner.clock.now_ms())

            next_rx_due = self._rx_queue[0][0] if self._rx_queue else None
            next_tx_due = self._tx_queue[0][0] if self._tx_queue else None

            if next_rx_due is not None and next_rx_due <= deadline_ms:
                limit = next_rx_due
                if next_tx_due is not None and next_tx_due < limit:
                    limit = next_tx_due
                got = self._poll_inner_until(limit)
                if got:
                    continue
                if next_tx_due is not None and next_tx_due < next_rx_due:
                    self._advance_and_flush_tx(next_tx_due)
                    continue
                due_ms, _, payload = heapq.heappop(self._rx_queue)
                self._advance_clock(due_ms)
                return payload

            if next_tx_due is not None and next_tx_due <= deadline_ms:
                got = self._poll_inner_until(next_tx_due)
                if got:
                    continue
                self._advance_and_flush_tx(next_tx_due)
                continue

            got = self._poll_inner_until(deadline_ms)
            if got:
                continue

            # Re-check queues in case inner produced something right at deadline_ms.
            if self._rx_queue and self._rx_queue[0][0] <= deadline_ms:
                continue
            if self._tx_queue and self._tx_queue[0][0] <= deadline_ms:
                continue
            return None

    def close(self) -> None:
        self._inner.close()

    def _poll_inner_until(self, limit_ms: int) -> bool:
        data = self._inner.recv(limit_ms)
        if data is None:
            return False
        now_ms = self._inner.clock.now_ms()
        self._rx_count += 1
        chunks, fired = apply_fault_rules("rx", self._rx_count, data, now_ms, self._rules)
        self._record_events(fired)
        for chunk in chunks:
            self._push_rx(chunk.due_ms, chunk.data)
        return True

    def _flush_due_tx(self, now_ms: int) -> None:
        while self._tx_queue and self._tx_queue[0][0] <= now_ms:
            _, _, payload = heapq.heappop(self._tx_queue)
            self._inner.send(payload)

    def _advance_and_flush_tx(self, target_ms: int) -> None:
        self._advance_clock(target_ms)
        self._flush_due_tx(target_ms)

    def _advance_clock(self, target_ms: int) -> None:
        clock = self._inner.clock
        if isinstance(clock, VirtualClock):
            clock.advance_to(target_ms)
        else:
            clock.wait_until(target_ms)

    def _push_tx(self, due_ms: int, data: bytes) -> None:
        self._order += 1
        heapq.heappush(self._tx_queue, (due_ms, self._order, data))

    def _push_rx(self, due_ms: int, data: bytes) -> None:
        self._order += 1
        heapq.heappush(self._rx_queue, (due_ms, self._order, data))

    def _record_events(self, fired: list[FaultEvent]) -> None:
        for ev in fired:
            self._events.append(ev)
            self._triggered_indices.add(ev.rule_index)
