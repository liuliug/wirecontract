"""Bounded streaming binary frame parser with CRC recovery and assembly timeout."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from wirecontract.codec import Frame, crc16_ccitt_false
from wirecontract.models import FrameSpec


@dataclass(frozen=True)
class ParseIssue:
    code: str
    discarded_bytes: int


@dataclass(frozen=True)
class ParseResult:
    frames: tuple[Frame, ...]
    issues: tuple[ParseIssue, ...]


class StreamParser:
    """Extracts validated frames from an arbitrary chunked byte stream.

    Handles coalesced frames, fragmented reads, leading noise, magic bytes inside
    payloads, CRC mismatches, invalid lengths, and truncated-frame timeouts while
    keeping the internal buffer strictly bounded.
    """

    def __init__(self, spec: FrameSpec) -> None:
        self._spec = spec
        self._buf = bytearray()
        self._frame_start_ms: int | None = None
        self._max_frame_size = spec.header_size + spec.max_payload + spec.trailer_size
        self._max_buffer_size = self._max_frame_size * 2

    @property
    def next_deadline_ms(self) -> int | None:
        if self._frame_start_ms is None:
            return None
        return self._frame_start_ms + self._spec.assembly_timeout_ms

    @property
    def buffered_len(self) -> int:
        return len(self._buf)

    def reset(self) -> None:
        self._buf.clear()
        self._frame_start_ms = None

    def feed(self, data: bytes, now_ms: int) -> ParseResult:
        frames: list[Frame] = []
        issues: list[ParseIssue] = []

        # First handle any already-expired partial frame before appending new bytes.
        expired = self.expire(now_ms)
        frames.extend(expired.frames)
        issues.extend(expired.issues)

        if data:
            self._buf.extend(data)
            if len(self._buf) > self._max_buffer_size:
                # Enforce hard upper bound by keeping only the most recent tail.
                overflow = len(self._buf) - self._max_buffer_size
                del self._buf[:overflow]
                self._frame_start_ms = None
                issues.append(ParseIssue(code="BUFFER_OVERFLOW", discarded_bytes=overflow))

        self._drain(now_ms, frames, issues)
        return ParseResult(frames=tuple(frames), issues=tuple(issues))

    def expire(self, now_ms: int) -> ParseResult:
        if self._frame_start_ms is None:
            return ParseResult(frames=(), issues=())
        if now_ms < self._frame_start_ms + self._spec.assembly_timeout_ms:
            return ParseResult(frames=(), issues=())

        frames: list[Frame] = []
        issues: list[ParseIssue] = [ParseIssue(code="ASSEMBLY_TIMEOUT", discarded_bytes=1)]
        # Drop the first magic byte and rescan so any valid frame following a truncated header
        # can still be recovered.
        del self._buf[:1]
        self._frame_start_ms = None
        self._drain(now_ms, frames, issues)
        return ParseResult(frames=tuple(frames), issues=tuple(issues))

    def _drain(self, now_ms: int, frames: list[Frame], issues: list[ParseIssue]) -> None:
        magic = self._spec.magic
        magic_len = len(magic)
        header_size = self._spec.header_size
        trailer_size = self._spec.trailer_size

        while self._buf:
            idx = self._buf.find(magic)
            if idx == -1:
                # Retain at most magic_len - 1 trailing bytes that could start a split magic.
                keep = min(len(self._buf), max(magic_len - 1, 0))
                if keep > 0 and self._buf[-keep:] != magic[:keep]:
                    # Check shorter suffix matches.
                    matched_keep = 0
                    for cand in range(keep, 0, -1):
                        if self._buf[-cand:] == magic[:cand]:
                            matched_keep = cand
                            break
                    keep = matched_keep
                discarded = len(self._buf) - keep
                if discarded > 0:
                    del self._buf[:discarded]
                    issues.append(ParseIssue(code="LEADING_NOISE", discarded_bytes=discarded))
                self._frame_start_ms = None
                return

            if idx > 0:
                del self._buf[:idx]
                issues.append(ParseIssue(code="LEADING_NOISE", discarded_bytes=idx))
                self._frame_start_ms = None

            # Buffer now starts with magic.
            if self._frame_start_ms is None:
                self._frame_start_ms = now_ms

            if len(self._buf) < header_size:
                return

            payload_len, seq, opcode = struct.unpack_from("<HHB", self._buf, magic_len)
            if payload_len > self._spec.max_payload:
                del self._buf[:1]
                self._frame_start_ms = None
                issues.append(ParseIssue(code="LENGTH_OVERFLOW", discarded_bytes=1))
                continue

            total_len = header_size + payload_len + trailer_size
            if len(self._buf) < total_len:
                return

            body = bytes(self._buf[magic_len : header_size + payload_len])
            expected_crc = struct.unpack_from("<H", self._buf, header_size + payload_len)[0]
            actual_crc = crc16_ccitt_false(body)
            if actual_crc != expected_crc:
                del self._buf[:1]
                self._frame_start_ms = None
                issues.append(ParseIssue(code="CRC_MISMATCH", discarded_bytes=1))
                continue

            payload = bytes(self._buf[header_size : header_size + payload_len])
            del self._buf[:total_len]
            self._frame_start_ms = None
            frames.append(Frame(sequence=seq, opcode=opcode, payload=payload))
