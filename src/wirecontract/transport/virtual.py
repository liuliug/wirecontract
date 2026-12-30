"""In-process deterministic loopback transport backed by ReferenceDevice."""

from __future__ import annotations

import heapq

from wirecontract.clock import VirtualClock
from wirecontract.models import Contract
from wirecontract.reference import UINT32_MAX, ReferenceDevice


class VirtualLoopback:
    """Connects a ContractRunner to an in-process ReferenceDevice with VirtualClock."""

    def __init__(
        self,
        contract: Contract,
        *,
        clock: VirtualClock | None = None,
        enable_dedup: bool = True,
    ) -> None:
        self._clock = clock if clock is not None else VirtualClock()
        self._device = ReferenceDevice(contract, enable_dedup=enable_dedup)
        self._rx_queue: list[tuple[int, int, bytes]] = []
        self._seq_id = 0
        self._next_wake_ms: int = UINT32_MAX
        self._opened = False

    @property
    def clock(self) -> VirtualClock:
        return self._clock

    @property
    def device(self) -> ReferenceDevice:
        return self._device

    def open(self) -> None:
        self._device.reset()
        self._rx_queue.clear()
        self._next_wake_ms = UINT32_MAX
        self._opened = True

    def send(self, data: bytes) -> None:
        if not self._opened:
            raise RuntimeError("VirtualLoopback is not open")
        now_ms = self._clock.now_ms()
        resp, next_wake = self._device.step(now_ms, data)
        self._next_wake_ms = next_wake
        if resp:
            self._push_rx(now_ms, resp)

    def recv(self, deadline_ms: int) -> bytes | None:
        if not self._opened:
            raise RuntimeError("VirtualLoopback is not open")
        while True:
            if self._rx_queue:
                due_ms, _, payload = self._rx_queue[0]
                if due_ms <= deadline_ms:
                    heapq.heappop(self._rx_queue)
                    self._clock.advance_to(due_ms)
                    return payload

            if self._next_wake_ms <= deadline_ms:
                wake_ms = self._next_wake_ms
                self._clock.advance_to(wake_ms)
                resp, next_wake = self._device.step(wake_ms, b"")
                self._next_wake_ms = next_wake
                if resp:
                    self._push_rx(wake_ms, resp)
                    continue
                continue

            self._clock.advance_to(deadline_ms)
            return None

    def close(self) -> None:
        self._opened = False

    def _push_rx(self, due_ms: int, data: bytes) -> None:
        self._seq_id += 1
        heapq.heappush(self._rx_queue, (due_ms, self._seq_id, data))
