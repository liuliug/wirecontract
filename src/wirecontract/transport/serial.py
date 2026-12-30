"""Optional pySerial transport for physical UART hardware testing."""

from __future__ import annotations

import contextlib
import importlib
from typing import Any

from wirecontract.clock import MonotonicClock
from wirecontract.errors import TransportError


class SerialTransport:
    """Real serial transport using `pyserial` (optional dependency `wirecontract[serial]`)."""

    def __init__(
        self,
        port: str,
        baud: int = 115200,
        *,
        clock: MonotonicClock | None = None,
        read_size: int = 256,
        serial_factory: Any | None = None,
    ) -> None:
        self._port = port
        self._baud = baud
        self._clock = clock if clock is not None else MonotonicClock()
        self._read_size = read_size
        self._serial_factory = serial_factory
        self._conn: Any | None = None

    @property
    def clock(self) -> MonotonicClock:
        return self._clock

    def open(self) -> None:
        factory = self._serial_factory
        if factory is None:
            try:
                serial_mod = importlib.import_module("serial")
            except ImportError as exc:
                raise TransportError(
                    "pyserial is not installed; install with `pip install wirecontract[serial]`"
                ) from exc
            factory = serial_mod.Serial
        try:
            self._conn = factory(port=self._port, baudrate=self._baud, timeout=0)
        except Exception as exc:
            raise TransportError(f"Failed to open serial port '{self._port}': {exc}") from exc

    def send(self, data: bytes) -> None:
        if self._conn is None:
            raise TransportError("SerialTransport is not open")
        try:
            self._conn.write(data)
            if hasattr(self._conn, "flush"):
                self._conn.flush()
        except Exception as exc:
            raise TransportError(f"Serial write failed: {exc}") from exc

    def recv(self, deadline_ms: int) -> bytes | None:
        if self._conn is None:
            raise TransportError("SerialTransport is not open")
        while True:
            remaining_ms = deadline_ms - self._clock.now_ms()
            if remaining_ms < 0:
                return None
            if hasattr(self._conn, "timeout"):
                self._conn.timeout = max(0.0, remaining_ms / 1000.0)
            try:
                data = self._conn.read(self._read_size)
            except Exception as exc:
                raise TransportError(f"Serial read failed: {exc}") from exc
            if data:
                return bytes(data)
            if self._clock.now_ms() >= deadline_ms:
                return None

    def close(self) -> None:
        conn = self._conn
        self._conn = None
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
