"""Unit tests for deterministic parser fuzzing."""

from __future__ import annotations

from pathlib import Path

from wirecontract.fuzz import fuzz_parser
from wirecontract.schema import load_contract_file

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_fuzz_parser_deterministic_and_passes() -> None:
    contract = load_contract_file(EXAMPLE)
    r1 = fuzz_parser(contract, seed=42, cases=100)
    r2 = fuzz_parser(contract, seed=42, cases=100)
    assert r1.exit_code == 0
    assert r1.passed == 100
    assert r1.issues_seen > 0
    assert r1.to_trace_dict() == r2.to_trace_dict()
