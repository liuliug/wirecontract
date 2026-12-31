"""Unit tests for YAML loading, JSON Schema validation, and semantic checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from wirecontract.errors import ContractValidationError
from wirecontract.schema import load_contract_file, load_contract_yaml

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "power_switch" / "contract.yaml"


def test_load_example_contract() -> None:
    contract = load_contract_file(EXAMPLE)
    assert contract.name == "power-switch"
    assert contract.schema_version == "v1alpha1"
    assert len(contract.messages) == 6
    assert len(contract.scenarios) == 4


def test_reject_duplicate_yaml_keys() -> None:
    text = EXAMPLE.read_text(encoding="utf-8") + "\nname: duplicate-name\n"
    with pytest.raises(ContractValidationError, match="Duplicate YAML key"):
        load_contract_yaml(text)


def test_reject_unknown_field_in_contract() -> None:
    text = EXAMPLE.read_text(encoding="utf-8") + "\nunexpected_top_key: true\n"
    with pytest.raises(ContractValidationError, match="Schema error"):
        load_contract_yaml(text)


def test_reject_duplicate_opcode() -> None:
    text = EXAMPLE.read_text(encoding="utf-8").replace("opcode: 0x02", "opcode: 0x01")
    with pytest.raises(ContractValidationError, match="Duplicate opcode"):
        load_contract_yaml(text)


def test_reject_invalid_transition_state() -> None:
    text = EXAMPLE.read_text(encoding="utf-8").replace('to: "ON"', 'to: "UNKNOWN"', 1)
    with pytest.raises(ContractValidationError, match="unknown state"):
        load_contract_yaml(text)


def test_reject_repeat_last_on_non_idempotent_command() -> None:
    target = (
        "      - request: SET_LEVEL\n"
        "        fields:\n"
        "          level: 50\n"
        "      - repeat_last: true"
    )
    text = EXAMPLE.read_text(encoding="utf-8").replace(
        target,
        "      - request: QUERY_STATE\n      - repeat_last: true",
    )
    with pytest.raises(ContractValidationError, match="repeat_last"):
        load_contract_yaml(text)


def test_reject_payload_exceeding_max_payload() -> None:
    text = EXAMPLE.read_text(encoding="utf-8").replace("max_payload: 64", "max_payload: 2")
    with pytest.raises(ContractValidationError, match="exceeds max_payload"):
        load_contract_yaml(text)


def test_reject_boolean_where_integer_required() -> None:
    text = EXAMPLE.read_text(encoding="utf-8").replace("timeout_ms: 50", "timeout_ms: true")
    with pytest.raises(ContractValidationError, match="Schema error"):
        load_contract_yaml(text)
