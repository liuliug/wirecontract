"""Unit tests for FrameCodec and golden CRC-16/CCITT-FALSE vectors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wirecontract.codec import Frame, FrameCodec, crc16_ccitt_false
from wirecontract.errors import CodecError
from wirecontract.schema import load_contract_file

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "power_switch" / "contract.yaml"
GOLDEN = ROOT / "tests" / "fixtures" / "golden_frames.json"


def test_crc16_ccitt_false_standard_check() -> None:
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    check = data["crc_check"]
    actual = crc16_ccitt_false(check["input_ascii"].encode("ascii"))
    assert actual == check["expected_u16"]
    assert f"{actual:04X}" == check["expected_hex"]


def test_golden_frames_roundtrip() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))["frames"]

    for entry in golden:
        expected_bytes = bytes.fromhex(entry["hex"])
        encoded = codec.encode(entry["name"], entry["sequence"], entry["fields"])
        assert encoded == expected_bytes, f"Mismatch for {entry['name']}"

        # Strip magic (2), len (2), seq (2), opcode (1) and crc (2).
        payload = expected_bytes[7:-2]
        opcode = expected_bytes[6]
        decoded = codec.decode(Frame(sequence=entry["sequence"], opcode=opcode, payload=payload))
        assert decoded.name == entry["name"]
        assert decoded.sequence == entry["sequence"]
        assert dict(decoded.fields) == entry["fields"]


def test_codec_rejects_out_of_range_field() -> None:
    contract = load_contract_file(EXAMPLE)
    codec = FrameCodec(contract)
    with pytest.raises(CodecError, match="> 100"):
        codec.encode("SET_LEVEL", 1, {"level": 101})
