"""Standalone replay of scenarios recorded in a Trace JSON file."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from wirecontract.errors import TraceError
from wirecontract.runner import ContractRunner
from wirecontract.schema import load_contract_dict
from wirecontract.trace import RunResult, load_trace
from wirecontract.transport.base import Transport


def replay_trace(
    trace_path: Path | str,
    transport_factory: Callable[[], Transport],
    *,
    transport_name: str,
    time_mode: Literal["virtual", "monotonic"],
    scenario_id: str | None = None,
) -> RunResult:
    trace_data = load_trace(trace_path)
    contract = load_contract_dict(trace_data["contract_snapshot"])

    recorded_ids = [
        entry["scenario"]
        for entry in trace_data.get("scenarios", [])
        if isinstance(entry, dict) and isinstance(entry.get("scenario"), str)
    ]
    if not recorded_ids:
        raise TraceError(f"Trace '{trace_path}' contains no scenario entries")

    if scenario_id is not None:
        if contract.get_scenario(scenario_id) is None:
            raise TraceError(f"Scenario '{scenario_id}' not found in trace contract snapshot")
        target_ids = [scenario_id]
    else:
        target_ids = recorded_ids

    seed = trace_data.get("seed") if isinstance(trace_data.get("seed"), int) else None
    runner = ContractRunner(
        contract,
        transport_factory,
        transport_name=transport_name,
        time_mode=time_mode,
        seed=seed,
    )
    return runner.run_all(target_ids)
