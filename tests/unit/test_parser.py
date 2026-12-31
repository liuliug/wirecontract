"""Unit and Hypothesis property tests for StreamParser."""

from __future__ import annotations

import struct
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from wirecontract.codec import FrameCodec
from wirecontract.parser import StreamParser
from wirecontract.schema import load_contract_file

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_coalesced_frames_and_noise_recovery() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)

    f1 = codec.encode("ENABLE", 1, {})
    f2 = codec.encode("SET_LEVEL", 2, {"level": 37})
    stream = b"\x00\xff\xa5junk" + f1 + b"\xaa" + f2

    res = parser.feed(stream, now_ms=0)
    assert len(res.frames) == 2
    assert res.frames[0].sequence == 1
    assert res.frames[1].sequence == 2
    assert any(issue.code == "LEADING_NOISE" for issue in res.issues)


def test_magic_inside_payload_does_not_split_frame() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)

    raw = codec.encode_frame(7, 0xFE, b"\xa5\x5a\x00\x00\xa5\x5a")
    res = parser.feed(raw, now_ms=0)
    assert len(res.frames) == 1
    assert res.frames[0].sequence == 7
    assert res.frames[0].payload == b"\xa5\x5a\x00\x00\xa5\x5a"


def test_crc_error_resynchronizes_to_next_valid_frame() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)

    good = codec.encode("SET_LEVEL", 10, {"level": 50})
    bad = bytearray(good)
    bad[-1] ^= 0xFF
    res = parser.feed(bytes(bad) + good, now_ms=0)
    assert len(res.frames) == 1
    assert res.frames[0].sequence == 10
    assert any(i.code == "CRC_MISMATCH" for i in res.issues)


def test_malicious_length_and_assembly_timeout_recovery() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)

    bad_len = contract.frame.magic + struct.pack("<HHB", 5000, 1, 0x01)
    good = codec.encode("ENABLE", 9, {})
    res1 = parser.feed(bad_len + good, now_ms=0)
    assert any(i.code == "LENGTH_OVERFLOW" for i in res1.issues)
    assert len(res1.frames) == 1
    assert res1.frames[0].sequence == 9

    # Truncated valid-length frame expires at assembly_timeout_ms.
    trunc = good[:-2]
    res2 = parser.feed(trunc, now_ms=100)
    assert res2.frames == ()
    assert parser.next_deadline_ms == 100 + contract.frame.assembly_timeout_ms

    res3 = parser.expire(100 + contract.frame.assembly_timeout_ms)
    assert any(i.code == "ASSEMBLY_TIMEOUT" for i in res3.issues)
    res4 = parser.feed(good, now_ms=100 + contract.frame.assembly_timeout_ms)
    assert len(res4.frames) == 1
    assert res4.frames[0].sequence == 9


def test_split_magic_across_chunks() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)

    frame = codec.encode("ENABLE", 3, {})
    # Feed noise ending with first magic byte, then rest of frame.
    r1 = parser.feed(b"\x11\x22\xa5", now_ms=0)
    assert r1.frames == ()
    r2 = parser.feed(frame[1:], now_ms=1)
    assert len(r2.frames) == 1
    assert r2.frames[0].sequence == 3


def test_assembly_timeout_exact_boundaries() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    frame = codec.encode("SET_LEVEL", 4, {"level": 42})
    split = 4
    timeout_ms = contract.frame.assembly_timeout_ms  # 20

    # At timeout_ms - 1 (19ms): partial frame is still alive and completes cleanly.
    p_before = StreamParser(contract.frame)
    assert p_before.feed(frame[:split], now_ms=0).frames == ()
    res_before = p_before.feed(frame[split:], now_ms=timeout_ms - 1)
    assert len(res_before.frames) == 1
    assert res_before.frames[0].sequence == 4
    assert res_before.issues == ()

    # At exactly timeout_ms (20ms): matches C99 `(now - start) >= timeout_ms` expiry.
    p_at = StreamParser(contract.frame)
    assert p_at.feed(frame[:split], now_ms=0).frames == ()
    res_at = p_at.feed(frame[split:], now_ms=timeout_ms)
    assert res_at.frames == ()
    assert any(i.code == "ASSEMBLY_TIMEOUT" for i in res_at.issues)

    # At timeout_ms + 1 (21ms): stale candidate must NOT resurrect.
    p_after = StreamParser(contract.frame)
    assert p_after.feed(frame[:split], now_ms=0).frames == ()
    res_after = p_after.feed(frame[split:], now_ms=timeout_ms + 1)
    assert res_after.frames == ()
    assert any(i.code == "ASSEMBLY_TIMEOUT" for i in res_after.issues)


def test_partial_reads_do_not_reset_deadline_and_resync_gets_fresh_deadline() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)
    frame = codec.encode("SET_LEVEL", 5, {"level": 12})
    timeout_ms = contract.frame.assembly_timeout_ms

    # Start candidate at t=10 -> deadline 30.
    assert parser.feed(frame[:3], now_ms=10).frames == ()
    assert parser.next_deadline_ms == 10 + timeout_ms

    # Arrival of more partial bytes at t=15 must NOT push out deadline.
    assert parser.feed(frame[3:5], now_ms=15).frames == ()
    assert parser.next_deadline_ms == 10 + timeout_ms

    # Truncated frame followed immediately by a fresh partial valid frame expires old one
    # and assigns a NEW deadline anchored at t=35.
    res = parser.feed(frame[:3], now_ms=35)
    assert any(i.code == "ASSEMBLY_TIMEOUT" for i in res.issues)
    assert parser.next_deadline_ms == 35 + timeout_ms


@settings(max_examples=80, deadline=None)
@given(
    seq=st.integers(min_value=0, max_value=65535),
    level=st.integers(min_value=0, max_value=100),
    cuts=st.lists(st.integers(min_value=0, max_value=10), max_size=12),
)
def test_property_arbitrary_fragmentation(seq: int, level: int, cuts: list[int]) -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)

    raw = codec.encode("SET_LEVEL", seq, {"level": level})
    positions = sorted({c for c in cuts if 0 < c < len(raw)})
    chunks: list[bytes] = []
    start = 0
    for pos in positions:
        chunks.append(raw[start:pos])
        start = pos
    chunks.append(raw[start:])

    found = []
    for chunk in chunks:
        res = parser.feed(chunk, now_ms=0)
        found.extend(res.frames)

    assert len(found) == 1
    assert found[0].sequence == seq
    assert codec.decode(found[0]).fields["level"] == level


@settings(max_examples=40, deadline=None)
@given(noise=st.binary(min_size=1, max_size=512))
def test_property_buffer_always_bounded(noise: bytes) -> None:
    contract = load_contract_file(EXAMPLE)
    parser = StreamParser(contract.frame)
    max_buf = (
        contract.frame.header_size + contract.frame.max_payload + contract.frame.trailer_size
    ) * 2
    parser.feed(noise, now_ms=0)
    assert parser.buffered_len <= max_buf
