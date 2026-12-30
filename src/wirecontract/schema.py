"""Safe YAML loading, JSON Schema validation, and semantic checks for v1alpha1 contracts."""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from pathlib import Path
from typing import Any, cast

import yaml
from jsonschema import Draft202012Validator

from wirecontract.errors import ContractValidationError
from wirecontract.models import (
    FIELD_SPECS,
    Contract,
    FaultRule,
    FieldDef,
    FrameSpec,
    IdempotencyPolicy,
    MessageDef,
    RetryPolicy,
    Scenario,
    ScenarioStep,
    StateMachine,
    StatusFieldRule,
    Transition,
)


class _StrictSafeLoader(yaml.SafeLoader):
    """YAML SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping_no_duplicates(
    loader: _StrictSafeLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            hash(key)
        except TypeError as exc:
            raise ContractValidationError(
                f"Unhashable YAML key at line {key_node.start_mark.line + 1}"
            ) from exc
        if key in mapping:
            raise ContractValidationError(
                f"Duplicate YAML key '{key}' at line {key_node.start_mark.line + 1}"
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_no_duplicates,
)


def _load_json_schema() -> dict[str, Any]:
    schema_file = resources.files("wirecontract.schemas").joinpath("v1alpha1.schema.json")
    return cast(dict[str, Any], json.loads(schema_file.read_text(encoding="utf-8")))


def _parse_hex_bytes(value: str, field_name: str, *, allow_empty: bool = False) -> bytes:
    cleaned = value.replace(" ", "").replace("_", "")
    if not cleaned:
        if allow_empty:
            return b""
        raise ContractValidationError(f"{field_name} cannot be empty")
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ContractValidationError(f"Invalid hex string in {field_name}: {value!r}") from exc


def canonical_contract_json(raw: dict[str, Any]) -> str:
    return json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def contract_sha256(contract: Contract) -> str:
    return hashlib.sha256(canonical_contract_json(contract.raw_dict).encode("utf-8")).hexdigest()


def load_contract_file(path: Path | str) -> Contract:
    contract_path = Path(path)
    if not contract_path.is_file():
        raise ContractValidationError(f"Contract file not found: {contract_path}")
    text = contract_path.read_text(encoding="utf-8")
    return load_contract_yaml(text)


def load_contract_yaml(text: str) -> Contract:
    try:
        loaded = yaml.load(text, Loader=_StrictSafeLoader)
    except yaml.YAMLError as exc:
        raise ContractValidationError(f"YAML parse error: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ContractValidationError("Contract root must be a YAML mapping")
    return load_contract_dict(loaded)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def load_contract_dict(raw: dict[str, Any]) -> Contract:
    # Reject booleans masquerading as ints before JSON Schema check (jsonschema handles it too).
    validator = Draft202012Validator(_load_json_schema())
    errors = sorted(validator.iter_errors(raw), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.absolute_path) or "<root>"
        raise ContractValidationError(f"Schema error at {location}: {first.message}")

    frame_raw = raw["frame"]
    magic = _parse_hex_bytes(frame_raw["magic_hex"], "frame.magic_hex")
    frame = FrameSpec(
        magic=magic,
        max_payload=frame_raw["max_payload"],
        assembly_timeout_ms=frame_raw["assembly_timeout_ms"],
    )

    messages: dict[str, MessageDef] = {}
    seen_opcodes: dict[int, str] = {}
    for msg_name, msg_raw in raw["messages"].items():
        opcode = msg_raw["opcode"]
        if opcode in seen_opcodes:
            raise ContractValidationError(
                f"Duplicate opcode 0x{opcode:02X} for '{seen_opcodes[opcode]}' and '{msg_name}'"
            )
        seen_opcodes[opcode] = msg_name

        field_defs: list[FieldDef] = []
        seen_fields: set[str] = set()
        for f_raw in msg_raw["fields"]:
            fname = f_raw["name"]
            if fname in seen_fields:
                raise ContractValidationError(f"Duplicate field '{fname}' in message '{msg_name}'")
            seen_fields.add(fname)
            ftype = f_raw["type"]
            length = f_raw.get("length")
            min_v = f_raw.get("min")
            max_v = f_raw.get("max")
            enum_raw = f_raw.get("enum", {})

            if ftype == "bytes":
                if length is None:
                    raise ContractValidationError(
                        f"Field '{msg_name}.{fname}' of type 'bytes' requires 'length'"
                    )
                if min_v is not None or max_v is not None or enum_raw:
                    raise ContractValidationError(
                        f"Field '{msg_name}.{fname}' of type 'bytes' cannot define min/max/enum"
                    )
            else:
                if length is not None:
                    raise ContractValidationError(
                        f"Integer field '{msg_name}.{fname}' cannot define 'length'"
                    )
                _, _, type_min, type_max = FIELD_SPECS[ftype]
                if min_v is not None and (min_v < type_min or min_v > type_max):
                    raise ContractValidationError(
                        f"Field '{msg_name}.{fname}' min={min_v} out of range for {ftype}"
                    )
                if max_v is not None and (max_v < type_min or max_v > type_max):
                    raise ContractValidationError(
                        f"Field '{msg_name}.{fname}' max={max_v} out of range for {ftype}"
                    )
                if min_v is not None and max_v is not None and min_v > max_v:
                    raise ContractValidationError(f"Field '{msg_name}.{fname}' has min > max")
                for e_name, e_val in enum_raw.items():
                    if e_val < type_min or e_val > type_max:
                        raise ContractValidationError(
                            f"Enum '{msg_name}.{fname}.{e_name}'={e_val} out of range for {ftype}"
                        )
                    if min_v is not None and e_val < min_v:
                        raise ContractValidationError(
                            f"Enum '{msg_name}.{fname}.{e_name}'={e_val} < min={min_v}"
                        )
                    if max_v is not None and e_val > max_v:
                        raise ContractValidationError(
                            f"Enum '{msg_name}.{fname}.{e_name}'={e_val} > max={max_v}"
                        )
                if len(set(enum_raw.values())) != len(enum_raw):
                    raise ContractValidationError(
                        f"Field '{msg_name}.{fname}' has duplicate enum integer values"
                    )

            field_defs.append(
                FieldDef(
                    name=fname,
                    field_type=ftype,
                    length=length,
                    min_value=min_v,
                    max_value=max_v,
                    enum=tuple(enum_raw.items()),
                )
            )

        msg_def = MessageDef(
            name=msg_name,
            opcode=opcode,
            kind=msg_raw["kind"],
            fields=tuple(field_defs),
            response=msg_raw.get("response"),
        )
        if msg_def.payload_size > frame.max_payload:
            raise ContractValidationError(
                f"Message '{msg_name}' payload ({msg_def.payload_size} bytes) exceeds "
                f"max_payload ({frame.max_payload} bytes)"
            )
        if msg_def.kind == "command" and not msg_def.response:
            raise ContractValidationError(f"Command '{msg_name}' must specify 'response'")
        if msg_def.kind == "response" and msg_def.response is not None:
            raise ContractValidationError(f"Response '{msg_name}' must not specify 'response'")
        messages[msg_name] = msg_def

    # Cross-check command -> response references.
    for msg in messages.values():
        if msg.kind == "command":
            assert msg.response is not None
            resp = messages.get(msg.response)
            if resp is None or resp.kind != "response":
                raise ContractValidationError(
                    f"Command '{msg.name}' references unknown or non-response '{msg.response}'"
                )

    retry_raw = raw["retry"]
    retry = RetryPolicy(
        timeout_ms=retry_raw["timeout_ms"],
        max_retries=retry_raw["max_retries"],
    )

    idem_raw = raw["idempotency"]
    idem_cmds: list[str] = list(idem_raw["commands"])
    if len(set(idem_cmds)) != len(idem_cmds):
        raise ContractValidationError("idempotency.commands must not contain duplicates")
    for cmd_name in idem_cmds:
        cmd_def = messages.get(cmd_name)
        if cmd_def is None or cmd_def.kind != "command":
            raise ContractValidationError(
                f"idempotency.commands references unknown command '{cmd_name}'"
            )

    sm_raw = raw["state_machine"]
    observed_msg = messages.get(sm_raw["observed_by"])
    if observed_msg is None or observed_msg.kind != "response":
        raise ContractValidationError(
            f"state_machine.observed_by '{sm_raw['observed_by']}' must be a response message"
        )
    observed_fields = {f.name: f for f in observed_msg.fields}
    state_field = sm_raw["state_field"]
    effect_field = sm_raw["effect_counter_field"]
    if state_field not in observed_fields:
        raise ContractValidationError(
            f"state_machine.state_field '{state_field}' missing from '{observed_msg.name}'"
        )
    if effect_field not in observed_fields:
        raise ContractValidationError(
            f"state_machine.effect_counter_field '{effect_field}' "
            f"missing from '{observed_msg.name}'"
        )
    state_codes: dict[str, int] = dict(sm_raw["state_codes"])
    if sm_raw["initial"] not in state_codes:
        raise ContractValidationError(
            f"state_machine.initial '{sm_raw['initial']}' is not in state_codes"
        )
    initial_status: dict[str, int] = dict(sm_raw["initial_status"])
    for fname, fdef in observed_fields.items():
        if fname not in initial_status:
            raise ContractValidationError(
                f"state_machine.initial_status missing field '{fname}' from '{observed_msg.name}'"
            )
        _check_int_field_value(fdef, initial_status[fname], f"initial_status.{fname}")
    extra_init = set(initial_status) - set(observed_fields)
    if extra_init:
        raise ContractValidationError(
            f"state_machine.initial_status has unknown fields: {sorted(extra_init)}"
        )
    if initial_status[state_field] != state_codes[sm_raw["initial"]]:
        raise ContractValidationError(
            "state_machine.initial_status state_field does not match state_codes[initial]"
        )

    # Identify ACK enum codes for validation.
    ack_messages = {
        messages[m.response]
        for m in messages.values()
        if m.kind == "command" and m.response != observed_msg.name and m.response is not None
    }
    if len(ack_messages) != 1:
        raise ContractValidationError(
            "v1alpha1 state machine requires all mutating commands to share one ACK response"
        )
    ack_msg = next(iter(ack_messages))
    code_field = next((f for f in ack_msg.fields if f.name == "code"), None)
    if code_field is None or not code_field.enum:
        raise ContractValidationError(
            f"ACK message '{ack_msg.name}' must define an integer enum field named 'code'"
        )
    ack_enum = code_field.enum_map()

    if idem_raw["conflict_ack"] not in ack_enum:
        raise ContractValidationError(
            f"idempotency.conflict_ack '{idem_raw['conflict_ack']}' not in ACK code enum"
        )
    default_reject_ack = sm_raw["default_reject"]["ack"]
    if default_reject_ack not in ack_enum:
        raise ContractValidationError(
            f"state_machine.default_reject.ack '{default_reject_ack}' not in ACK code enum"
        )

    idempotency = IdempotencyPolicy(
        commands=tuple(idem_cmds),
        cache_entries=idem_raw["cache_entries"],
        conflict_ack=idem_raw["conflict_ack"],
    )

    transitions: list[Transition] = []
    seen_pairs: set[tuple[str, str]] = set()
    for tr_raw in sm_raw["transitions"]:
        src = tr_raw["from"]
        dst = tr_raw["to"]
        cmd = tr_raw["command"]
        ack_name = tr_raw["ack"]
        if src not in state_codes or dst not in state_codes:
            raise ContractValidationError(
                f"Transition {src} --{cmd}--> {dst} uses unknown state name"
            )
        cmd_def = messages.get(cmd)
        if cmd_def is None or cmd_def.kind != "command":
            raise ContractValidationError(f"Transition references unknown command '{cmd}'")
        if ack_name not in ack_enum:
            raise ContractValidationError(
                f"Transition {src} --{cmd}--> {dst} references unknown ACK '{ack_name}'"
            )
        pair = (src, cmd)
        if pair in seen_pairs:
            raise ContractValidationError(
                f"Duplicate transition for state '{src}' and command '{cmd}'"
            )
        seen_pairs.add(pair)

        cmd_fields = {f.name: f for f in cmd_def.fields}
        rules: list[StatusFieldRule] = []
        for sf_name, sf_val in tr_raw.get("status_fields", {}).items():
            if sf_name not in observed_fields:
                raise ContractValidationError(
                    f"Transition status_fields '{sf_name}' missing from '{observed_msg.name}'"
                )
            if isinstance(sf_val, dict):
                req_field = sf_val["from_request"]
                if req_field not in cmd_fields:
                    raise ContractValidationError(
                        f"Transition status_fields '{sf_name}' references unknown "
                        f"request field '{cmd}.{req_field}'"
                    )
                rules.append(StatusFieldRule(field_name=sf_name, from_request=req_field))
            else:
                _check_int_field_value(observed_fields[sf_name], sf_val, f"status_fields.{sf_name}")
                rules.append(StatusFieldRule(field_name=sf_name, literal_value=sf_val))

        transitions.append(
            Transition(
                from_state=src,
                command=cmd,
                to_state=dst,
                ack=ack_name,
                effect_delta=tr_raw["effect_delta"],
                status_fields=tuple(rules),
            )
        )

    state_machine = StateMachine(
        initial=sm_raw["initial"],
        initial_status=tuple(initial_status.items()),
        observed_by=observed_msg.name,
        state_field=state_field,
        effect_counter_field=effect_field,
        state_codes=tuple(state_codes.items()),
        default_reject_ack=default_reject_ack,
        transitions=tuple(transitions),
    )

    scenarios: list[Scenario] = []
    seen_scenarios: set[str] = set()
    for sc_raw in raw["scenarios"]:
        sc_id = sc_raw["id"]
        if sc_id in seen_scenarios:
            raise ContractValidationError(f"Duplicate scenario id '{sc_id}'")
        seen_scenarios.add(sc_id)

        faults: list[FaultRule] = []
        for f_raw in sc_raw.get("faults", []):
            noise_bytes = None
            if "hex" in f_raw:
                noise_bytes = _parse_hex_bytes(
                    f_raw["hex"], f"scenarios.{sc_id}.faults.hex", allow_empty=False
                )
            faults.append(
                FaultRule(
                    direction=f_raw["direction"],
                    nth=f_raw["nth"],
                    action=f_raw["action"],
                    delay_ms=f_raw.get("delay_ms"),
                    copies=f_raw.get("copies"),
                    spacing_ms=f_raw.get("spacing_ms"),
                    offset=f_raw.get("offset"),
                    mask=f_raw.get("mask"),
                    keep=f_raw.get("keep"),
                    noise_bytes=noise_bytes,
                )
            )

        steps: list[ScenarioStep] = []
        last_cmd: str | None = None
        for idx, st_raw in enumerate(sc_raw["steps"]):
            expect_attempts = st_raw.get("expect_attempts")
            if expect_attempts is not None and expect_attempts > retry.max_attempts:
                raise ContractValidationError(
                    f"Scenario '{sc_id}' step {idx}: expect_attempts={expect_attempts} "
                    f"exceeds max_attempts={retry.max_attempts}"
                )
            if st_raw.get("repeat_last"):
                if last_cmd is None or last_cmd not in idempotency.commands:
                    raise ContractValidationError(
                        f"Scenario '{sc_id}' step {idx}: repeat_last must follow "
                        "an idempotent command request"
                    )
                resp_name = messages[last_cmd].response
                assert resp_name is not None
                expect_fields = _validate_expect_fields(
                    messages[resp_name],
                    st_raw.get("expect_fields", {}),
                    f"scenarios.{sc_id}.steps[{idx}]",
                )
                steps.append(
                    ScenarioStep(
                        repeat_last=True,
                        expect_fields=tuple(expect_fields.items()),
                        expect_attempts=expect_attempts,
                    )
                )
                continue

            req_name = st_raw["request"]
            cmd_def = messages.get(req_name)
            if cmd_def is None or cmd_def.kind != "command":
                raise ContractValidationError(
                    f"Scenario '{sc_id}' step {idx}: unknown command '{req_name}'"
                )
            last_cmd = req_name
            parsed_fields = _validate_request_fields(
                cmd_def, st_raw.get("fields", {}), f"scenarios.{sc_id}.steps[{idx}]"
            )
            assert cmd_def.response is not None
            expect_fields = _validate_expect_fields(
                messages[cmd_def.response],
                st_raw.get("expect_fields", {}),
                f"scenarios.{sc_id}.steps[{idx}]",
            )
            steps.append(
                ScenarioStep(
                    request=req_name,
                    fields=tuple(parsed_fields.items()),
                    expect_fields=tuple(expect_fields.items()),
                    expect_attempts=expect_attempts,
                )
            )

        scenarios.append(
            Scenario(
                scenario_id=sc_id,
                faults=tuple(faults),
                steps=tuple(steps),
            )
        )

    return Contract(
        schema_version=raw["schema_version"],
        name=raw["name"],
        frame=frame,
        messages=messages,
        retry=retry,
        idempotency=idempotency,
        state_machine=state_machine,
        scenarios=tuple(scenarios),
        raw_dict=raw,
    )


def _check_int_field_value(fdef: FieldDef, value: Any, context: str) -> None:
    if not _is_int(value):
        raise ContractValidationError(f"{context}: expected integer for '{fdef.name}'")
    if fdef.field_type == "bytes":
        raise ContractValidationError(f"{context}: bytes field '{fdef.name}' is not integer")
    _, _, type_min, type_max = FIELD_SPECS[fdef.field_type]
    if value < type_min or value > type_max:
        raise ContractValidationError(
            f"{context}: value {value} out of range for {fdef.field_type}"
        )
    if fdef.min_value is not None and value < fdef.min_value:
        raise ContractValidationError(f"{context}: value {value} < min {fdef.min_value}")
    if fdef.max_value is not None and value > fdef.max_value:
        raise ContractValidationError(f"{context}: value {value} > max {fdef.max_value}")
    if fdef.enum and value not in fdef.enum_map().values():
        raise ContractValidationError(f"{context}: value {value} not in enum for '{fdef.name}'")


def _validate_request_fields(
    cmd: MessageDef,
    raw_fields: dict[str, Any],
    context: str,
) -> dict[str, int | bytes]:
    expected = {f.name: f for f in cmd.fields}
    missing = set(expected) - set(raw_fields)
    extra = set(raw_fields) - set(expected)
    if missing:
        raise ContractValidationError(f"{context}: missing fields {sorted(missing)} for {cmd.name}")
    if extra:
        raise ContractValidationError(f"{context}: unknown fields {sorted(extra)} for {cmd.name}")

    result: dict[str, int | bytes] = {}
    for fdef in cmd.fields:
        val = raw_fields[fdef.name]
        if fdef.field_type == "bytes":
            if not isinstance(val, str):
                raise ContractValidationError(
                    f"{context}: bytes field '{fdef.name}' must be a hex string"
                )
            b = _parse_hex_bytes(val, f"{context}.{fdef.name}")
            if len(b) != fdef.length:
                raise ContractValidationError(
                    f"{context}: bytes field '{fdef.name}' expected length {fdef.length}, "
                    f"got {len(b)}"
                )
            result[fdef.name] = b
        else:
            _check_int_field_value(fdef, val, f"{context}.{fdef.name}")
            result[fdef.name] = val
    return result


def _validate_expect_fields(
    resp: MessageDef,
    raw_fields: dict[str, Any],
    context: str,
) -> dict[str, int]:
    expected = {f.name: f for f in resp.fields}
    extra = set(raw_fields) - set(expected)
    if extra:
        raise ContractValidationError(
            f"{context}: unknown expect_fields {sorted(extra)} for {resp.name}"
        )
    result: dict[str, int] = {}
    for fname, val in raw_fields.items():
        _check_int_field_value(expected[fname], val, f"{context}.expect_fields.{fname}")
        result[fname] = val
    return result
