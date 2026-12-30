"""Unit tests for raw-chunk fault injection rules and out-of-order scheduling."""

from __future__ import annotations

from pathlib import Path

from wirecontract.codec import FrameCodec
from wirecontract.faults import apply_fault_rules
from wirecontract.models import FaultRule
from wirecontract.schema import load_contract_file
from wirecontract.transport.fault import FaultInjectingTransport
from wirecontract.transport.virtual import VirtualLoopback

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_all_fault_actions_unit() -> None:
    data = b"\x01\x02\x03\x04\x05"

    chunks, ev = apply_fault_rules("rx", 1, data, 10, (FaultRule("rx", 1, "drop"),))
    assert chunks == []
    assert ev[0].action == "drop"

    chunks, _ = apply_fault_rules("rx", 1, data, 10, (FaultRule("rx", 1, "delay", delay_ms=25),))
    assert chunks[0].due_ms == 35

    chunks, _ = apply_fault_rules(
        "tx", 1, data, 0, (FaultRule("tx", 1, "duplicate", copies=2, spacing_ms=5),)
    )
    assert [c.due_ms for c in chunks] == [0, 5, 10]

    chunks, _ = apply_fault_rules(
        "rx", 1, data, 0, (FaultRule("rx", 1, "flip", offset=2, mask=0xFF),)
    )
    assert chunks[0].data == b"\x01\x02\xfc\x04\x05"

    chunks, _ = apply_fault_rules("rx", 1, data, 0, (FaultRule("rx", 1, "truncate", keep=3),))
    assert chunks[0].data == b"\x01\x02\x03"

    chunks, _ = apply_fault_rules(
        "rx", 1, data, 0, (FaultRule("rx", 1, "noise", noise_bytes=b"\xaa\xbb"),)
    )
    assert chunks[0].data == b"\xaa\xbb" + data


def test_out_of_order_delivery_via_delay() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    base = VirtualLoopback(contract)
    ft = FaultInjectingTransport(
        base,
        (FaultRule(direction="rx", nth=1, action="delay", delay_ms=30),),
    )
    ft.open()
    ft.send(codec.encode("ENABLE", 1, {}))
    ft.send(codec.encode("QUERY_STATE", 2, {}))

    first = ft.recv(50)
    first_time = ft.clock.now_ms()
    second = ft.recv(50)
    second_time = ft.clock.now_ms()

    assert first is not None and second is not None
    # QUERY_STATE (rx #2, delay 0) arrives before ENABLE ACK (rx #1, delay 30).
    assert first_time == 0
    assert second_time == 30
    assert first[6] == 0x81  # STATUS
    assert second[6] == 0x80  # ACK
    ft.close()


def test_deadline_exact_arrival_precedes_timeout() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    base = VirtualLoopback(contract)
    ft = FaultInjectingTransport(
        base,
        (FaultRule(direction="rx", nth=1, action="delay", delay_ms=50),),
    )
    ft.open()
    ft.send(codec.encode("ENABLE", 1, {}))
    resp = ft.recv(50)
    assert resp is not None
    assert ft.clock.now_ms() == 50
    ft.close()


def test_future_delayed_rx_does_not_overshoot_caller_deadline() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    base = VirtualLoopback(contract)
    ft = FaultInjectingTransport(
        base,
        (FaultRule(direction="rx", nth=1, action="delay", delay_ms=100),),
    )
    ft.open()
    ft.send(codec.encode("ENABLE", 1, {}))
    assert ft.recv(60) is None
    assert ft.clock.now_ms() == 60
    late = ft.recv(120)
    assert late is not None
    assert ft.clock.now_ms() == 100
    ft.close()
