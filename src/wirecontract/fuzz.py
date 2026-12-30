"""Deterministic seeded fuzz testing for StreamParser."""

from __future__ import annotations

import random
import struct
from dataclasses import dataclass
from typing import Any

from wirecontract.codec import FrameCodec
from wirecontract.models import Contract
from wirecontract.parser import StreamParser
from wirecontract.schema import contract_sha256


@dataclass(frozen=True)
class FuzzResult:
    seed: int
    cases: int
    passed: int
    issues_seen: int
    failures: list[dict[str, Any]]
    contract_sha256: str
    contract_snapshot: dict[str, Any]

    @property
    def exit_code(self) -> int:
        return 1 if self.failures else 0

    def to_trace_dict(self) -> dict[str, Any]:
        return {
            "trace_version": "v1alpha1",
            "contract_sha256": self.contract_sha256,
            "contract_snapshot": self.contract_snapshot,
            "transport": "fuzz",
            "time_mode": "virtual",
            "seed": self.seed,
            "cases": self.cases,
            "passed": self.passed,
            "issues_seen": self.issues_seen,
            "failures": self.failures,
        }


def fuzz_parser(contract: Contract, *, seed: int = 42, cases: int = 200) -> FuzzResult:
    """Run deterministic parser mutation tests verifying bounded memory and recovery."""
    rng = random.Random(seed)
    codec = FrameCodec(contract)
    spec = contract.frame
    max_buf = (spec.header_size + spec.max_payload + spec.trailer_size) * 2
    magic = spec.magic

    valid_commands = [m for m in contract.messages.values() if m.kind == "command"]
    anchor_cmd = valid_commands[0]
    anchor_fields: dict[str, int | bytes] = {}
    for fdef in anchor_cmd.fields:
        if fdef.field_type == "bytes":
            assert fdef.length is not None
            anchor_fields[fdef.name] = b"\x00" * fdef.length
        elif fdef.enum:
            anchor_fields[fdef.name] = next(iter(fdef.enum_map().values()))
        elif fdef.min_value is not None:
            anchor_fields[fdef.name] = fdef.min_value
        else:
            anchor_fields[fdef.name] = 0

    failures: list[dict[str, Any]] = []
    issues_seen = 0

    for case_idx in range(cases):
        parser = StreamParser(spec)
        now_ms = 0
        seq = (case_idx % 65000) + 1
        sentinel = codec.encode(anchor_cmd.name, seq, anchor_fields)
        mode = case_idx % 5

        if mode == 0:
            # Random noise prefix followed by valid sentinel frame.
            noise_len = rng.randint(1, 200)
            blob = rng.randbytes(noise_len) + sentinel
        elif mode == 1:
            # Malicious oversized length header followed by valid sentinel frame.
            bad_len = spec.max_payload + rng.randint(1, 10000)
            bad_hdr = magic + struct.pack("<HHB", bad_len, seq, anchor_cmd.opcode)
            blob = bad_hdr + rng.randbytes(rng.randint(0, 32)) + sentinel
        elif mode == 2:
            # Corrupted CRC copy followed by valid sentinel frame.
            corrupt = bytearray(sentinel)
            corrupt[-1] ^= rng.randint(1, 255)
            blob = bytes(corrupt) + sentinel
        elif mode == 3:
            # Truncated valid-length frame, expire assembly timeout, then valid sentinel.
            trunc = sentinel[: rng.randint(len(magic) + 1, len(sentinel) - 1)]
            res1 = parser.feed(trunc, now_ms)
            issues_seen += len(res1.issues)
            now_ms += spec.assembly_timeout_ms + 1
            res2 = parser.expire(now_ms)
            issues_seen += len(res2.issues)
            blob = sentinel
        else:
            # Payload bytes containing embedded magic bytes.
            embedded_len = min(spec.max_payload, max(len(magic) * 2, 4))
            embedded_payload = (magic * ((embedded_len // len(magic)) + 1))[:embedded_len]
            embedded_frame = codec.encode_frame(seq, 0xFE, embedded_payload)
            blob = embedded_frame + sentinel

        # Feed in random chunk sizes to exercise fragmentation and coalescing.
        offset = 0
        recovered = False
        while offset < len(blob):
            step = rng.randint(1, max(1, min(17, len(blob) - offset)))
            chunk = blob[offset : offset + step]
            offset += step
            res = parser.feed(chunk, now_ms)
            issues_seen += len(res.issues)
            if parser.buffered_len > max_buf:
                failures.append(
                    {
                        "case": case_idx,
                        "mode": mode,
                        "reason": f"buffer exceeded limit {parser.buffered_len} > {max_buf}",
                        "input_hex": blob.hex().upper(),
                    }
                )
                break
            for frame in res.frames:
                if frame.sequence == seq and frame.opcode == anchor_cmd.opcode:
                    recovered = True

        if not recovered and not any(f["case"] == case_idx for f in failures):
            failures.append(
                {
                    "case": case_idx,
                    "mode": mode,
                    "reason": "parser failed to recover sentinel frame",
                    "input_hex": blob.hex().upper(),
                }
            )

    return FuzzResult(
        seed=seed,
        cases=cases,
        passed=cases - len(failures),
        issues_seen=issues_seen,
        failures=failures,
        contract_sha256=contract_sha256(contract),
        contract_snapshot=contract.raw_dict,
    )
