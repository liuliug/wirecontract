"""Subprocess transport bridging Python VirtualClock to an external C99 adapter binary."""

from __future__ import annotations

import heapq
import queue
import struct
import subprocess
import threading
from pathlib import Path

from wirecontract.clock import VirtualClock
from wirecontract.errors import TransportError
from wirecontract.reference import UINT32_MAX

_HEADER_STRUCT = struct.Struct("<IH")
_MAX_BRIDGE_RESP_LEN = 4096


class SubprocessTransport:
    """Communicates with a target binary via length-prefixed stdin/stdout bridge frames.

    Host -> Target: [virtual_time_ms:u32 LE][chunk_length:u16 LE][raw_wire_bytes]
    Target -> Host: [next_wake_ms:u32 LE][response_length:u16 LE][raw_wire_bytes]
    """

    def __init__(
        self,
        target: str | Path,
        *,
        clock: VirtualClock | None = None,
        io_timeout_s: float = 5.0,
    ) -> None:
        self._target = Path(target)
        self._clock = clock if clock is not None else VirtualClock()
        self._io_timeout_s = io_timeout_s
        self._proc: subprocess.Popen[bytes] | None = None
        self._rx_queue: list[tuple[int, int, bytes]] = []
        self._order = 0
        self._next_wake_ms: int = UINT32_MAX
        self._reader_thread: threading.Thread | None = None
        self._read_queue: queue.Queue[bytes | BaseException | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._stderr_thread: threading.Thread | None = None

    @property
    def clock(self) -> VirtualClock:
        return self._clock

    def open(self) -> None:
        if not self._target.is_file():
            raise TransportError(f"Subprocess target not found: {self._target}")
        self._rx_queue.clear()
        self._next_wake_ms = UINT32_MAX
        self._stderr_lines.clear()
        self._read_queue = queue.Queue()
        try:
            self._proc = subprocess.Popen(
                [str(self._target)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
        except OSError as exc:
            raise TransportError(f"Failed to start target '{self._target}': {exc}") from exc

        assert self._proc.stdout is not None and self._proc.stderr is not None
        stdout = self._proc.stdout
        stderr = self._proc.stderr

        def _read_stdout() -> None:
            try:
                while True:
                    hdr = _read_exact(stdout, _HEADER_STRUCT.size)
                    if hdr is None:
                        self._read_queue.put(None)
                        return
                    next_wake, resp_len = _HEADER_STRUCT.unpack(hdr)
                    if resp_len > _MAX_BRIDGE_RESP_LEN:
                        self._read_queue.put(
                            TransportError(
                                f"Subprocess response length {resp_len} exceeds bridge limit "
                                f"{_MAX_BRIDGE_RESP_LEN}"
                            )
                        )
                        return
                    payload = b""
                    if resp_len > 0:
                        raw = _read_exact(stdout, resp_len)
                        if raw is None:
                            self._read_queue.put(
                                TransportError("Unexpected EOF reading subprocess response payload")
                            )
                            return
                        payload = raw
                    self._read_queue.put(_HEADER_STRUCT.pack(next_wake, resp_len) + payload)
            except BaseException as exc:
                self._read_queue.put(exc)

        def _read_stderr() -> None:
            for line in stderr:
                text = line.decode("utf-8", errors="replace").rstrip()
                if len(self._stderr_lines) < 50:
                    self._stderr_lines.append(text)

        self._reader_thread = threading.Thread(target=_read_stdout, daemon=True)
        self._reader_thread.start()
        self._stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
        self._stderr_thread.start()

    def send(self, data: bytes) -> None:
        now_ms = self._clock.now_ms()
        resp, next_wake = self._exchange(now_ms, data)
        self._next_wake_ms = next_wake
        if resp:
            self._push_rx(now_ms, resp)

    def recv(self, deadline_ms: int) -> bytes | None:
        while True:
            if self._rx_queue and self._rx_queue[0][0] <= deadline_ms:
                due_ms, _, payload = heapq.heappop(self._rx_queue)
                self._clock.advance_to(due_ms)
                return payload

            if self._next_wake_ms <= deadline_ms:
                wake_ms = self._next_wake_ms
                self._clock.advance_to(wake_ms)
                resp, next_wake = self._exchange(wake_ms, b"")
                self._next_wake_ms = next_wake
                if resp:
                    self._push_rx(wake_ms, resp)
                continue

            self._clock.advance_to(deadline_ms)
            return None

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=1.0)
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=1.0)

    def _exchange(self, now_ms: int, data: bytes) -> tuple[bytes, int]:
        if self._proc is None or self._proc.stdin is None:
            raise TransportError("SubprocessTransport is not open")
        if now_ms < 0 or now_ms >= UINT32_MAX:
            raise TransportError(
                f"Virtual time {now_ms} ms out of supported u32 bridge range [0, {UINT32_MAX - 1}]"
            )
        if len(data) > 0xFFFF:
            raise TransportError(f"Chunk length {len(data)} exceeds bridge u16 limit")
        packet = _HEADER_STRUCT.pack(now_ms, len(data)) + data
        try:
            self._proc.stdin.write(packet)
            self._proc.stdin.flush()
        except OSError as exc:
            raise TransportError(self._format_error(f"Write to subprocess failed: {exc}")) from exc

        try:
            item = self._read_queue.get(timeout=self._io_timeout_s)
        except queue.Empty as exc:
            raise TransportError(
                self._format_error(f"Subprocess timed out after {self._io_timeout_s}s")
            ) from exc

        if item is None:
            raise TransportError(self._format_error("Subprocess exited unexpectedly"))
        if isinstance(item, BaseException):
            raise TransportError(self._format_error(str(item))) from item

        next_wake, resp_len = _HEADER_STRUCT.unpack_from(item, 0)
        payload = item[_HEADER_STRUCT.size : _HEADER_STRUCT.size + resp_len]
        return payload, next_wake

    def _push_rx(self, due_ms: int, data: bytes) -> None:
        self._order += 1
        heapq.heappush(self._rx_queue, (due_ms, self._order, data))

    def _format_error(self, message: str) -> str:
        if self._stderr_lines:
            tail = " | ".join(self._stderr_lines[-5:])
            return f"{message} (stderr: {tail})"
        return message


def _read_exact(stream: object, size: int) -> bytes | None:
    buf = bytearray()
    read_fn = stream.read  # type: ignore[attr-defined]
    while len(buf) < size:
        chunk = read_fn(size - len(buf))
        if not chunk:
            if not buf:
                return None
            raise TransportError(f"Truncated subprocess read ({len(buf)}/{size} bytes before EOF)")
        buf.extend(chunk)
    return bytes(buf)
