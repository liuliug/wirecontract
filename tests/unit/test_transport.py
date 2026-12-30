"""Unit tests for VirtualLoopback and transport abstractions."""

from __future__ import annotations

from pathlib import Path

from wirecontract.codec import FrameCodec
from wirecontract.parser import StreamParser
from wirecontract.schema import load_contract_file
from wirecontract.transport.virtual import VirtualLoopback

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_virtual_loopback_timeout_does_not_sleep() -> None:
    contract = load_contract_file(EXAMPLE)
    t = VirtualLoopback(contract)
    t.open()
    assert t.recv(50) is None
    assert t.clock.now_ms() == 50
    t.close()


def test_virtual_loopback_conflict_and_fifo_dedup() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)
    t = VirtualLoopback(contract)
    t.open()

    # ENABLE seq=1
    t.send(codec.encode("ENABLE", 1, {}))
    r1 = t.recv(50)
    assert r1 is not None
    m1 = codec.decode(parser.feed(r1, t.clock.now_ms()).frames[0])
    assert m1.fields["code"] == 0

    # Same seq=1, different command -> SEQ_CONFLICT (2)
    t.send(codec.encode("DISABLE", 1, {}))
    r2 = t.recv(50)
    assert r2 is not None
    m2 = codec.decode(parser.feed(r2, t.clock.now_ms()).frames[0])
    assert m2.fields["code"] == 2
    t.close()
