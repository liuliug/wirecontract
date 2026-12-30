"""Deterministic single-in-flight contract scenario runner."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Literal

from wirecontract.codec import FrameCodec, Message
from wirecontract.errors import CodecError, TransportError
from wirecontract.models import Contract, Scenario
from wirecontract.parser import StreamParser
from wirecontract.state import ProtocolStateModel
from wirecontract.trace import FailureInfo, RunResult, ScenarioResult, build_run_result
from wirecontract.transport.base import Transport
from wirecontract.transport.fault import FaultInjectingTransport


class ContractRunner:
    """Executes contract scenarios against a transport factory."""

    def __init__(
        self,
        contract: Contract,
        transport_factory: Callable[[], Transport],
        *,
        transport_name: str = "virtual",
        time_mode: Literal["virtual", "monotonic"] = "virtual",
        seed: int | None = None,
    ) -> None:
        self._contract = contract
        self._transport_factory = transport_factory
        self._transport_name = transport_name
        self._time_mode = time_mode
        self._seed = seed
        self._codec = FrameCodec(contract)

    def run_all(self, scenario_ids: list[str] | None = None) -> RunResult:
        if scenario_ids:
            selected: list[Scenario] = []
            for sid in scenario_ids:
                sc = self._contract.get_scenario(sid)
                if sc is None:
                    raise KeyError(f"Unknown scenario: '{sid}'")
                selected.append(sc)
        else:
            selected = list(self._contract.scenarios)

        results = [self.run_scenario(sc) for sc in selected]
        return build_run_result(
            self._contract,
            self._transport_name,
            self._time_mode,
            results,
            seed=self._seed,
        )

    def run_scenario(self, scenario: Scenario) -> ScenarioResult:
        res = ScenarioResult(
            scenario=scenario.scenario_id,
            result="passed",
            faults=[rule.to_dict() for rule in scenario.faults],
        )
        base_transport = self._transport_factory()
        fault_transport: FaultInjectingTransport | None = None
        if scenario.faults:
            fault_transport = FaultInjectingTransport(base_transport, scenario.faults)
            transport: Transport = fault_transport
        else:
            transport = base_transport

        parser = StreamParser(self._contract.frame)
        model = ProtocolStateModel(self._contract)
        next_seq = 1
        last_request: tuple[str, int, dict[str, int | bytes], bytes, int] | None = None

        def _flush_fault_events() -> None:
            if fault_transport is None:
                return
            for fe in fault_transport.drain_events():
                res.events.append(
                    {
                        "time_ms": fe.time_ms,
                        "type": "fault",
                        "direction": fe.direction,
                        "nth": fe.nth,
                        "action": fe.action,
                    }
                )

        try:
            transport.open()
            for step in scenario.steps:
                if step.repeat_last:
                    assert last_request is not None
                    cmd_name, seq, req_fields, raw_req, expected_ack_code = last_request
                    is_repeat = True
                else:
                    assert step.request is not None
                    cmd_name = step.request
                    seq = next_seq
                    next_seq = (next_seq + 1) & 0xFFFF or 1
                    req_fields = dict(step.fields)
                    raw_req = self._codec.encode(cmd_name, seq, req_fields)
                    expected_ack_code = model.expected_ack_code(cmd_name)
                    is_repeat = False

                cmd_def = self._contract.messages[cmd_name]
                assert cmd_def.response is not None
                expected_resp_name = cmd_def.response
                res.requests += 1

                matched_msg: Message | None = None
                attempts = 0
                for attempt in range(1, self._contract.retry.max_attempts + 1):
                    attempts = attempt
                    res.attempts += 1
                    if attempt > 1:
                        res.retries += 1

                    tx_time = transport.clock.now_ms()
                    res.events.append(
                        {
                            "time_ms": tx_time,
                            "type": "tx",
                            "message": cmd_name,
                            "sequence": seq,
                            "attempt": attempt,
                            "data_hex": raw_req.hex().upper(),
                        }
                    )
                    transport.send(raw_req)
                    _flush_fault_events()

                    deadline_ms = tx_time + self._contract.retry.timeout_ms
                    while True:
                        chunk = transport.recv(deadline_ms)
                        _flush_fault_events()
                        now_ms = transport.clock.now_ms()
                        if chunk is None:
                            expired = parser.expire(now_ms)
                            for issue in expired.issues:
                                res.events.append(
                                    {
                                        "time_ms": now_ms,
                                        "type": "parse_issue",
                                        "code": issue.code,
                                        "discarded_bytes": issue.discarded_bytes,
                                    }
                                )
                            res.events.append(
                                {
                                    "time_ms": now_ms,
                                    "type": "timeout",
                                    "sequence": seq,
                                    "attempt": attempt,
                                }
                            )
                            break

                        parsed = parser.feed(chunk, now_ms)
                        for issue in parsed.issues:
                            res.events.append(
                                {
                                    "time_ms": now_ms,
                                    "type": "parse_issue",
                                    "code": issue.code,
                                    "discarded_bytes": issue.discarded_bytes,
                                }
                            )
                        for frame in parsed.frames:
                            try:
                                msg = self._codec.decode(frame)
                            except CodecError as exc:
                                res.events.append(
                                    {
                                        "time_ms": now_ms,
                                        "type": "parse_issue",
                                        "code": "DECODE_ERROR",
                                        "detail": str(exc),
                                    }
                                )
                                continue
                            res.events.append(
                                {
                                    "time_ms": now_ms,
                                    "type": "rx",
                                    "message": msg.name,
                                    "sequence": msg.sequence,
                                    "fields": _json_fields(msg.fields),
                                }
                            )
                            if msg.sequence == seq and msg.name == expected_resp_name:
                                matched_msg = msg
                                break
                        if matched_msg is not None:
                            break
                    if matched_msg is not None:
                        break

                if matched_msg is None:
                    model.mark_unknown()
                    res.result = "failed"
                    res.failure = FailureInfo(
                        code="REQUEST_TIMEOUT",
                        message=(
                            f"No valid {expected_resp_name} for {cmd_name} (seq={seq}) "
                            f"after {attempts} attempts"
                        ),
                    )
                    return res

                if step.expect_attempts is not None and attempts != step.expect_attempts:
                    res.result = "failed"
                    res.failure = FailureInfo(
                        code="ATTEMPT_COUNT_MISMATCH",
                        message=(
                            f"Expected {step.expect_attempts} attempts for {cmd_name}, "
                            f"got {attempts}"
                        ),
                        field="attempts",
                        expected=step.expect_attempts,
                        actual=attempts,
                    )
                    return res

                if expected_resp_name == self._contract.state_machine.observed_by:
                    failure = _verify_status(
                        matched_msg,
                        dict(step.expect_fields),
                        model,
                    )
                    if failure is not None:
                        res.result = "failed"
                        res.failure = failure
                        return res
                else:
                    # Validate ACK expectations.
                    expect_map = dict(step.expect_fields)
                    if "code" in expect_map:
                        actual_code = matched_msg.fields["code"]
                        if actual_code != expect_map["code"]:
                            res.result = "failed"
                            actual_disp = _fmt_field_value(actual_code)
                            res.failure = FailureInfo(
                                code="ACK_MISMATCH",
                                message=(
                                    f"Expected {cmd_name} ACK code={expect_map['code']}, "
                                    f"got {actual_disp}"
                                ),
                                field="code",
                                expected=expect_map["code"],
                                actual=actual_code if isinstance(actual_code, int) else actual_disp,
                            )
                            return res
                    elif not model.is_unknown:
                        actual_code = matched_msg.fields["code"]
                        if actual_code != expected_ack_code:
                            res.result = "failed"
                            actual_disp = _fmt_field_value(actual_code)
                            res.failure = FailureInfo(
                                code="ACK_MISMATCH",
                                message=(
                                    f"Expected {cmd_name} ACK code={expected_ack_code}, "
                                    f"got {actual_disp}"
                                ),
                                field="code",
                                expected=expected_ack_code,
                                actual=actual_code if isinstance(actual_code, int) else actual_disp,
                            )
                            return res

                    for fname, exp_val in expect_map.items():
                        actual_val = matched_msg.fields.get(fname)
                        if actual_val != exp_val:
                            res.result = "failed"
                            actual_disp = _fmt_field_value(actual_val)
                            res.failure = FailureInfo(
                                code="FIELD_MISMATCH",
                                message=(
                                    f"Field '{fname}' mismatch: "
                                    f"expected {exp_val}, got {actual_disp}"
                                ),
                                field=fname,
                                expected=exp_val,
                                actual=actual_val if isinstance(actual_val, int) else actual_disp,
                            )
                            return res

                    if not is_repeat and not model.is_unknown:
                        model.apply_command(cmd_name, req_fields)
                    if not is_repeat:
                        last_request = (cmd_name, seq, req_fields, raw_req, expected_ack_code)

            # Enforce that every declared fault rule actually fired.
            if fault_transport is not None:
                triggered = fault_transport.triggered_rule_indices
                for idx, rule in enumerate(scenario.faults):
                    if idx not in triggered:
                        res.result = "failed"
                        res.failure = FailureInfo(
                            code="FAULT_NOT_TRIGGERED",
                            message=(
                                f"Fault rule #{idx + 1} ({rule.direction} nth={rule.nth} "
                                f"action={rule.action}) was never triggered"
                            ),
                        )
                        return res

            return res
        except TransportError as exc:
            res.result = "error"
            res.failure = FailureInfo(code="TRANSPORT_ERROR", message=str(exc))
            return res
        except Exception as exc:
            res.result = "error"
            res.failure = FailureInfo(code="INTERNAL_ERROR", message=str(exc))
            return res
        finally:
            with contextlib.suppress(Exception):
                transport.close()


def _verify_status(
    msg: Message,
    expect_fields: dict[str, int],
    model: ProtocolStateModel,
) -> FailureInfo | None:
    for fname, exp_val in expect_fields.items():
        actual = msg.fields.get(fname)
        if actual != exp_val:
            actual_disp = _fmt_field_value(actual)
            return FailureInfo(
                code="STATE_FIELD_MISMATCH",
                message=f"STATUS field '{fname}' expected {exp_val}, got {actual_disp}",
                field=fname,
                expected=exp_val,
                actual=actual if isinstance(actual, int) else actual_disp,
            )
    if not model.is_unknown:
        for fname, exp_val in model.expected_status.items():
            actual = msg.fields.get(fname)
            if actual != exp_val:
                actual_disp = _fmt_field_value(actual)
                return FailureInfo(
                    code="STATE_FIELD_MISMATCH",
                    message=(
                        f"STATUS field '{fname}' diverged from contract model: "
                        f"expected {exp_val}, got {actual_disp}"
                    ),
                    field=fname,
                    expected=exp_val,
                    actual=actual if isinstance(actual, int) else actual_disp,
                )
    return None


def _fmt_field_value(value: int | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.hex().upper()
    return str(value)


def _json_fields(fields: dict[str, int | bytes] | object) -> dict[str, int | str]:
    assert isinstance(fields, dict)
    out: dict[str, int | str] = {}
    for k, v in fields.items():
        out[k] = v.hex().upper() if isinstance(v, bytes) else v
    return out
