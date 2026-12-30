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
