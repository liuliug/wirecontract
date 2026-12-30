"""Unit tests for Trace JSON round-trip, replay, and JUnit XML."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from wirecontract.replay import replay_trace
from wirecontract.report import write_junit_xml
from wirecontract.runner import ContractRunner
from wirecontract.schema import load_contract_dict, load_contract_file
from wirecontract.trace import load_trace, write_trace
from wirecontract.transport.virtual import VirtualLoopback

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_trace_write_load_and_replay(tmp_path: Path) -> None:
    contract = load_contract_file(EXAMPLE)
    runner = ContractRunner(contract, lambda: VirtualLoopback(contract))
    result = runner.run_all()

    trace_path = tmp_path / "trace.json"
    junit_path = tmp_path / "junit.xml"
    write_trace(result, trace_path)
    write_junit_xml(result, junit_path)

    loaded = load_trace(trace_path)
    snap_contract = load_contract_dict(loaded["contract_snapshot"])
    replayed = replay_trace(
        trace_path,
        lambda: VirtualLoopback(snap_contract),
        transport_name="virtual",
        time_mode="virtual",
        scenario_id="lost_ack",
    )
    assert replayed.exit_code == 0
    assert replayed.passed_count == 1

    tree = ET.parse(junit_path)
    root = tree.getroot()
    assert root.attrib["tests"] == "4"
    assert root.attrib["failures"] == "0"
    assert root.attrib["errors"] == "0"
