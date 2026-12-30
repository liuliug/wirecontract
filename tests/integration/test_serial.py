"""Unit-level integration tests for SerialTransport using a fake serial object."""

from __future__ import annotations

from wirecontract.transport.serial import SerialTransport


class _FakeSerial:
    def __init__(self, port: str, baudrate: int, timeout: float = 0) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.written: list[bytes] = []
        self.rx_chunks: list[bytes] = [b"\xa5\x5a"]
        self.closed = False

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)

    def flush(self) -> None:
        pass

    def read(self, size: int) -> bytes:
        if self.rx_chunks:
            return self.rx_chunks.pop(0)
        return b""

    def close(self) -> None:
        self.closed = True


def test_serial_transport_send_recv_timeout_and_close() -> None:
    holder: list[_FakeSerial] = []

    def _factory(port: str, baudrate: int, timeout: float = 0) -> _FakeSerial:
        conn = _FakeSerial(port, baudrate, timeout)
        holder.append(conn)
        return conn

    t = SerialTransport("COM99", 115200, serial_factory=_factory)
    t.open()
    t.send(b"\x01\x02")
    assert holder[0].written == [b"\x01\x02"]
    assert t.recv(t.clock.now_ms() + 10) == b"\xa5\x5a"
    assert t.recv(t.clock.now_ms()) is None
    t.close()
    assert holder[0].closed is True
