"""Integration tests against the compiled standalone C99 reference adapter."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from wirecontract.runner import ContractRunner
from wirecontract.schema import load_contract_file
from wirecontract.transport.subprocess import SubprocessTransport

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "power_switch" / "contract.yaml"


def _find_binary(env_name: str, stem: str) -> Path | None:
    from_env = os.environ.get(env_name)
    if from_env:
        return Path(from_env)
    candidates = [
        ROOT / "build" / "c_adapter" / stem,
        ROOT / "build" / "c_adapter" / f"{stem}.exe",
        ROOT / "build" / "c_adapter" / "Release" / f"{stem}.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


@pytest.mark.requires_c
def test_c_adapter_passes_all_scenarios_and_buggy_variant_fails() -> None:
    require = os.environ.get("WC_REQUIRE_C_ADAPTER") == "1"
    good_bin = _find_binary("WC_C_ADAPTER_BIN", "wc_device")
    buggy_bin = _find_binary("WC_C_ADAPTER_BUGGY_BIN", "wc_device_no_dedup")

    if good_bin is None or buggy_bin is None or not good_bin.is_file() or not buggy_bin.is_file():
        if require:
            pytest.fail("C adapter binaries are required when WC_REQUIRE_C_ADAPTER=1")
        pytest.skip("C adapter binaries not built in this environment")

    contract = load_contract_file(EXAMPLE)

    good_runner = ContractRunner(
        contract,
        lambda: SubprocessTransport(good_bin),
        transport_name="subprocess",
    )
    good_res = good_runner.run_all()
    assert good_res.exit_code == 0, [(s.scenario, s.result, s.failure) for s in good_res.scenarios]
    assert good_res.passed_count == 4

    buggy_runner = ContractRunner(
        contract,
        lambda: SubprocessTransport(buggy_bin),
        transport_name="subprocess",
    )
    sc = contract.get_scenario("lost_ack")
    assert sc is not None
    buggy_res = buggy_runner.run_scenario(sc)
    assert buggy_res.result == "failed"
    assert buggy_res.failure is not None
    assert buggy_res.failure.code == "STATE_FIELD_MISMATCH"
    assert buggy_res.failure.field == "apply_count"
    assert buggy_res.failure.expected == 2
    assert buggy_res.failure.actual == 3
