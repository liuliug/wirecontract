"""Immutable data models representing a validated v1alpha1 protocol contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

FieldType = Literal["u8", "u16", "u32", "i8", "i16", "i32", "bytes"]
MessageKind = Literal["command", "response"]
FaultDirection = Literal["tx", "rx"]
FaultAction = Literal["drop", "delay", "duplicate", "flip", "truncate", "noise"]

FIELD_SPECS: dict[str, tuple[str, int, int, int]] = {
    # type: (struct format, byte width, min value, max value)
    "u8": ("<B", 1, 0, 0xFF),
    "u16": ("<H", 2, 0, 0xFFFF),
    "u32": ("<I", 4, 0, 0xFFFFFFFF),
    "i8": ("<b", 1, -0x80, 0x7F),
    "i16": ("<h", 2, -0x8000, 0x7FFF),
    "i32": ("<i", 4, -0x80000000, 0x7FFFFFFF),
}


@dataclass(frozen=True)
class FieldDef:
    name: str
    field_type: FieldType
    length: int | None = None
    min_value: int | None = None
    max_value: int | None = None
    enum: tuple[tuple[str, int], ...] = ()

    @property
    def byte_width(self) -> int:
        if self.field_type == "bytes":
            assert self.length is not None
            return self.length
        return FIELD_SPECS[self.field_type][1]

    def enum_map(self) -> dict[str, int]:
        return dict(self.enum)


@dataclass(frozen=True)
class FrameSpec:
    magic: bytes
    max_payload: int
    assembly_timeout_ms: int
    byte_order: Literal["little"] = "little"
    checksum_algorithm: Literal["crc16-ccitt-false"] = "crc16-ccitt-false"

    @property
    def header_size(self) -> int:
        # magic + u16 length + u16 sequence + u8 opcode
        return len(self.magic) + 2 + 2 + 1

    @property
    def trailer_size(self) -> int:
        # u16 crc
        return 2


@dataclass(frozen=True)
class MessageDef:
    name: str
    opcode: int
    kind: MessageKind
    fields: tuple[FieldDef, ...]
    response: str | None = None

    @property
    def payload_size(self) -> int:
        return sum(f.byte_width for f in self.fields)


@dataclass(frozen=True)
class RetryPolicy:
    timeout_ms: int
    max_retries: int
    sequence_policy: Literal["reuse"] = "reuse"
    retry_on: Literal["timeout"] = "timeout"

    @property
    def max_attempts(self) -> int:
        return 1 + self.max_retries


@dataclass(frozen=True)
class IdempotencyPolicy:
    commands: tuple[str, ...]
    cache_entries: int
    conflict_ack: str
    key: Literal["sequence"] = "sequence"
    duplicate_policy: Literal["replay_response"] = "replay_response"
    conflict_policy: Literal["reject"] = "reject"


@dataclass(frozen=True)
class StatusFieldRule:
    field_name: str
    literal_value: int | None = None
    from_request: str | None = None


@dataclass(frozen=True)
class Transition:
    from_state: str
    command: str
    to_state: str
    ack: str
    effect_delta: int
    status_fields: tuple[StatusFieldRule, ...] = ()


@dataclass(frozen=True)
class StateMachine:
    initial: str
    initial_status: tuple[tuple[str, int], ...]
    observed_by: str
    state_field: str
    effect_counter_field: str
    state_codes: tuple[tuple[str, int], ...]
    default_reject_ack: str
    transitions: tuple[Transition, ...]

    def state_code_map(self) -> dict[str, int]:
        return dict(self.state_codes)

    def initial_status_map(self) -> dict[str, int]:
        return dict(self.initial_status)

    def find_transition(self, from_state: str, command: str) -> Transition | None:
        for tr in self.transitions:
            if tr.from_state == from_state and tr.command == command:
                return tr
        return None


@dataclass(frozen=True)
class FaultRule:
    direction: FaultDirection
    nth: int
    action: FaultAction
    delay_ms: int | None = None
    copies: int | None = None
    spacing_ms: int | None = None
    offset: int | None = None
    mask: int | None = None
    keep: int | None = None
    noise_bytes: bytes | None = None

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "direction": self.direction,
            "nth": self.nth,
            "action": self.action,
        }
        if self.delay_ms is not None:
            data["delay_ms"] = self.delay_ms
        if self.copies is not None:
            data["copies"] = self.copies
        if self.spacing_ms is not None:
            data["spacing_ms"] = self.spacing_ms
        if self.offset is not None:
            data["offset"] = self.offset
        if self.mask is not None:
            data["mask"] = self.mask
        if self.keep is not None:
            data["keep"] = self.keep
        if self.noise_bytes is not None:
            data["hex"] = self.noise_bytes.hex().upper()
        return data


@dataclass(frozen=True)
class ScenarioStep:
    request: str | None = None
    repeat_last: bool = False
    fields: tuple[tuple[str, int | bytes], ...] = ()
    expect_fields: tuple[tuple[str, int], ...] = ()
    expect_attempts: int | None = None


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    faults: tuple[FaultRule, ...]
    steps: tuple[ScenarioStep, ...]


@dataclass(frozen=True)
class Contract:
    schema_version: str
    name: str
    frame: FrameSpec
    messages: dict[str, MessageDef]
    retry: RetryPolicy
    idempotency: IdempotencyPolicy
    state_machine: StateMachine
    scenarios: tuple[Scenario, ...]
    raw_dict: dict[str, object]

    @property
    def messages_by_opcode(self) -> dict[int, MessageDef]:
        return {msg.opcode: msg for msg in self.messages.values()}

    def get_scenario(self, scenario_id: str) -> Scenario | None:
        for sc in self.scenarios:
            if sc.scenario_id == scenario_id:
                return sc
        return None
