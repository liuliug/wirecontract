"""Unit tests for ContractRunner determinism, idempotency, and fault enforcement."""

from __future__ import annotations

from pathlib import Path

from wirecontract.models import FaultRule, Scenario, ScenarioStep
from wirecontract.runner import ContractRunner
from wirecontract.schema import load_contract_file
from wirecontract.transport.virtual import VirtualLoopback

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_all_example_scenarios_pass_on_conforming_device() -> None:
    contract = load_contract_file(EXAMPLE)
    runner = ContractRunner(contract, lambda: VirtualLoopback(contract))
    result = runner.run_all()
    assert result.exit_code == 0
    assert result.passed_count == 4
    assert result.failed_count == 0


def test_lost_ack_catches_non_dedup_device() -> None:
    contract = load_contract_file(EXAMPLE)
    runner = ContractRunner(
        contract,
        lambda: VirtualLoopback(contract, enable_dedup=False),
    )
    sc = contract.get_scenario("lost_ack")
    assert sc is not None
    res = runner.run_scenario(sc)
    assert res.result == "failed"
    assert res.failure is not None
    assert res.failure.code == "STATE_FIELD_MISMATCH"
    assert res.failure.field == "apply_count"
    assert res.failure.expected == 2
    assert res.failure.actual == 3


def test_untriggered_fault_fails_scenario() -> None:
    contract = load_contract_file(EXAMPLE)
    sc = Scenario(
        scenario_id="untriggered",
        faults=(FaultRule(direction="rx", nth=99, action="drop"),),
        steps=(ScenarioStep(request="ENABLE"),),
    )
    runner = ContractRunner(contract, lambda: VirtualLoopback(contract))
    res = runner.run_scenario(sc)
    assert res.result == "failed"
    assert res.failure is not None
    assert res.failure.code == "FAULT_NOT_TRIGGERED"


def test_determinism_across_100_runs() -> None:
    contract = load_contract_file(EXAMPLE)
    runner = ContractRunner(contract, lambda: VirtualLoopback(contract))
    baseline = runner.run_all().to_trace_dict()
    for _ in range(99):
        current = runner.run_all().to_trace_dict()
        assert current == baseline


def test_repeat_last_replays_exact_bytes_and_cached_reject_ack() -> None:
    contract = load_contract_file(EXAMPLE)
    sc = Scenario(
        scenario_id="repeat_reject",
        faults=(),
        steps=(
            ScenarioStep(
                request="SET_LEVEL",
                fields=(("level", 50),),
                expect_fields=(("code", 1),),
            ),
            ScenarioStep(repeat_last=True, expect_fields=(("code", 1),)),
            ScenarioStep(
                request="QUERY_STATE",
                expect_fields=(("mode", 0), ("level", 0), ("apply_count", 0)),
            ),
        ),
    )
    runner = ContractRunner(contract, lambda: VirtualLoopback(contract))
    res = runner.run_scenario(sc)
    assert res.result == "passed"
    tx_events = [e for e in res.events if e["type"] == "tx"]
    assert len(tx_events) == 3
    # repeat_last sends byte-for-byte identical frame and preserves seq=1; QUERY_STATE gets seq=2.
    assert tx_events[0]["sequence"] == 1
    assert tx_events[1]["sequence"] == 1
    assert tx_events[0]["data_hex"] == tx_events[1]["data_hex"]
    assert tx_events[2]["sequence"] == 2


def test_fifo_dedup_cache_eviction_does_not_refresh_on_hit() -> None:
    from wirecontract.codec import FrameCodec
    from wirecontract.parser import StreamParser

    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    parser = StreamParser(contract.frame)
    t = VirtualLoopback(contract)
    t.open()

    def _send(cmd: str, seq: int, fields: dict[str, int | bytes]) -> int:
        t.send(codec.encode(cmd, seq, fields))
        raw = t.recv(50)
        assert raw is not None
        msg = codec.decode(parser.feed(raw, t.clock.now_ms()).frames[0])
        val = msg.fields["code"]
        assert isinstance(val, int)
        return val

    # Fill entry 1 with ENABLE (seq=1 -> OK).
    assert _send("ENABLE", 1, {}) == 0
    # Hit entry 1 again; under strict FIFO this must NOT refresh seq=1's age.
    assert _send("ENABLE", 1, {}) == 0
    # Fill entries 2..16 (15 more unique mutating commands).
    for seq in range(2, 17):
        assert _send("SET_LEVEL", seq, {"level": seq}) == 0
    # Push entry 17, which must evict entry 1 (FIFO).
    assert _send("SET_LEVEL", 17, {"level": 17}) == 0
    # Now seq=1 is evicted; sending DISABLE with seq=1 executes cleanly (OK=0), not SEQ_CONFLICT.
    assert _send("DISABLE", 1, {}) == 0
    t.close()
