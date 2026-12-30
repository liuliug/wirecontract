"""Deterministic trace serialization and result data structures."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from wirecontract.errors import TraceError
from wirecontract.models import Contract
from wirecontract.schema import contract_sha256

TRACE_VERSION = "v1alpha1"
Outcome = Literal["passed", "failed", "error"]


@dataclass(frozen=True)
class FailureInfo:
    code: str
    message: str
    field: str | None = None
    expected: int | str | None = None
    actual: int | str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field is not None:
            data["field"] = self.field
        if self.expected is not None:
            data["expected"] = self.expected
        if self.actual is not None:
            data["actual"] = self.actual
        return data


@dataclass
class ScenarioResult:
    scenario: str
    result: Outcome
    requests: int = 0
    attempts: int = 0
    retries: int = 0
    faults: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    failure: FailureInfo | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "scenario": self.scenario,
            "faults": self.faults,
            "events": self.events,
            "requests": self.requests,
            "attempts": self.attempts,
            "retries": self.retries,
            "result": self.result,
        }
        if self.failure is not None:
            data["failure"] = self.failure.to_dict()
        return data


@dataclass
class RunResult:
    contract_name: str
    contract_sha256: str
    contract_snapshot: dict[str, Any]
    transport: str
    time_mode: Literal["virtual", "monotonic"]
    scenarios: list[ScenarioResult]
    seed: int | None = None

    @property
    def passed_count(self) -> int:
        return sum(1 for s in self.scenarios if s.result == "passed")

    @property
    def failed_count(self) -> int:
        return sum(1 for s in self.scenarios if s.result == "failed")

    @property
    def error_count(self) -> int:
        return sum(1 for s in self.scenarios if s.result == "error")

    @property
    def exit_code(self) -> int:
        if self.error_count > 0:
            return 3
        if self.failed_count > 0:
            return 1
        return 0

    def to_trace_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "trace_version": TRACE_VERSION,
            "contract_sha256": self.contract_sha256,
            "contract_snapshot": self.contract_snapshot,
            "transport": self.transport,
            "time_mode": self.time_mode,
            "scenarios": [s.to_dict() for s in self.scenarios],
        }
        if self.seed is not None:
            payload["seed"] = self.seed
        return payload


def build_run_result(
    contract: Contract,
    transport_name: str,
    time_mode: Literal["virtual", "monotonic"],
    scenarios: list[ScenarioResult],
    *,
    seed: int | None = None,
) -> RunResult:
    return RunResult(
        contract_name=contract.name,
        contract_sha256=contract_sha256(contract),
        contract_snapshot=contract.raw_dict,
        transport=transport_name,
        time_mode=time_mode,
        scenarios=scenarios,
        seed=seed,
    )


def write_trace(result: RunResult | dict[str, Any], path: Path | str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = result.to_trace_dict() if isinstance(result, RunResult) else result
    target.write_text(
        json.dumps(data, indent=2, sort_keys=False, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_trace(path: Path | str) -> dict[str, Any]:
    target = Path(path)
    if not target.is_file():
        raise TraceError(f"Trace file not found: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TraceError(f"Invalid JSON trace '{target}': {exc}") from exc
    if not isinstance(data, dict) or data.get("trace_version") != TRACE_VERSION:
        raise TraceError(f"Unsupported or invalid trace format in '{target}'")
    if "contract_snapshot" not in data or not isinstance(data["contract_snapshot"], dict):
        raise TraceError(f"Trace '{target}' is missing 'contract_snapshot'")
    return data
