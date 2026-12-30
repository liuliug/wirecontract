"""Synchronous Transport protocol shared by virtual, subprocess, and serial backends."""

from __future__ import annotations

from typing import Protocol

from wirecontract.clock import Clock


class Transport(Protocol):
    @property
    def clock(self) -> Clock: ...

    def open(self) -> None: ...

    def send(self, data: bytes) -> None: ...

    def recv(self, deadline_ms: int) -> bytes | None: ...

    def close(self) -> None: ...
