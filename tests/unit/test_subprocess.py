"""Unit tests for SubprocessTransport safety, pipe bounds, and timeout guards."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

from wirecontract.clock import VirtualClock
from wirecontract.errors import TransportError
from wirecontract.transport.subprocess import SubprocessTransport


def _write_helper(tmp_path: Path, code: str) -> Path:
    script = tmp_path / "helper.py"
    script.write_text(textwrap.dedent(code), encoding="utf-8")
    return script


class _PythonScriptTransport(SubprocessTransport):
    """Runs a Python helper script directly so pipe tests work without a C compiler."""

    def __init__(self, script: Path, *, io_timeout_s: float = 0.5) -> None:
        super().__init__(script, clock=VirtualClock(), io_timeout_s=io_timeout_s)

    def open(self) -> None:
        import queue
        import subprocess
        import threading

        self._rx_queue.clear()
        self._next_wake_ms = 0xFFFFFFFF
        self._stderr_lines.clear()
        self._read_queue = queue.Queue()
        self._proc = subprocess.Popen(
            [sys.executable, str(self._target)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        assert self._proc.stdout is not None and self._proc.stderr is not None
        stdout = self._proc.stdout
        stderr = self._proc.stderr

        from wirecontract.transport.subprocess import (
            _HEADER_STRUCT,
            _MAX_BRIDGE_RESP_LEN,
            _read_exact,
        )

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
                            TransportError(f"resp_len {resp_len} exceeds {_MAX_BRIDGE_RESP_LEN}")
                        )
                        return
                    payload = b""
                    if resp_len > 0:
                        raw = _read_exact(stdout, resp_len)
                        if raw is None:
                            self._read_queue.put(TransportError("truncated payload"))
                            return
                        payload = raw
                    self._read_queue.put(_HEADER_STRUCT.pack(next_wake, resp_len) + payload)
            except BaseException as exc:
                self._read_queue.put(exc)

        def _read_stderr() -> None:
            for line in stderr:
                if len(self._stderr_lines) < 50:
                    self._stderr_lines.append(line.decode("utf-8", errors="replace").rstrip())

        self._reader_thread = threading.Thread(target=_read_stdout, daemon=True)
        self._reader_thread.start()
        self._stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
        self._stderr_thread.start()


def test_subprocess_rejects_oversized_response_length(tmp_path: Path) -> None:
    helper = _write_helper(
        tmp_path,
        """
        import struct, sys
        sys.stdin.buffer.read(6)
        sys.stdout.buffer.write(struct.pack("<IH", 0xFFFFFFFF, 60000))
        sys.stdout.buffer.flush()
        """,
    )
    t = _PythonScriptTransport(helper)
    t.open()
    try:
        with pytest.raises(TransportError, match="exceeds"):
            t.send(b"")
    finally:
        t.close()


def test_subprocess_handles_truncated_header_and_early_exit(tmp_path: Path) -> None:
    helper = _write_helper(
        tmp_path,
        """
        import sys
        sys.stdin.buffer.read(6)
        sys.stdout.buffer.write(b"\\x01\\x02")
        sys.stdout.buffer.flush()
        """,
    )
    t = _PythonScriptTransport(helper)
    t.open()
    try:
        with pytest.raises(TransportError, match="Truncated subprocess read"):
            t.send(b"")
    finally:
        t.close()


def test_subprocess_times_out_when_child_hangs(tmp_path: Path) -> None:
    helper = _write_helper(
        tmp_path,
        """
        import sys, time
        sys.stdin.buffer.read(6)
        time.sleep(5.0)
        """,
    )
    t = _PythonScriptTransport(helper, io_timeout_s=0.3)
    t.open()
    try:
        with pytest.raises(TransportError, match="timed out"):
            t.send(b"")
    finally:
        t.close()


def test_subprocess_rejects_time_at_u32_sentinel(tmp_path: Path) -> None:
    helper = _write_helper(
        tmp_path,
        """
        import struct, sys
        hdr = sys.stdin.buffer.read(6)
        if hdr:
            sys.stdout.buffer.write(struct.pack("<IH", 0xFFFFFFFF, 0))
            sys.stdout.buffer.flush()
        """,
    )
    t = _PythonScriptTransport(helper)
    t.clock.advance_to(0xFFFFFFFF)
    t.open()
    try:
        with pytest.raises(TransportError, match="u32 bridge range"):
            t.send(b"")
    finally:
        t.close()


def test_subprocess_drains_large_stderr_without_deadlock(tmp_path: Path) -> None:
    helper = _write_helper(
        tmp_path,
        """
        import struct, sys
        hdr = sys.stdin.buffer.read(6)
        _, n = struct.unpack("<IH", hdr)
        if n:
            sys.stdin.buffer.read(n)
        sys.stderr.write(("x" * 1024 + "\\n") * 200)
        sys.stderr.flush()
        sys.stdout.buffer.write(struct.pack("<IH", 0xFFFFFFFF, 2) + b"ok")
        sys.stdout.buffer.flush()
        """,
    )
    t = _PythonScriptTransport(helper, io_timeout_s=2.0)
    t.open()
    try:
        t.send(b"hi")
        assert t.recv(10) == b"ok"
    finally:
        t.close()
