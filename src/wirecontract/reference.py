"""In-process Python reference device implementing the v1alpha1 protocol semantics."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from wirecontract.codec import Frame, FrameCodec
from wirecontract.errors import CodecError
from wirecontract.models import Contract
from wirecontract.parser import StreamParser

UINT32_MAX = 0xFFFFFFFF


@dataclass(frozen=True)
class _CacheEntry:
    sequence: int
    opcode: int
    payload: bytes
    response_bytes: bytes


class ReferenceDevice:
    """Conforming reference device used by VirtualLoopback."""

    def __init__(self, contract: Contract, *, enable_dedup: bool = True) -> None:
        self._contract = contract
        self._codec = FrameCodec(contract)
        self._parser = StreamParser(contract.frame)
        self._enable_dedup = enable_dedup
        self._sm = contract.state_machine
        self._state = self._sm.initial
        self._status: dict[str, int] = dict(self._sm.initial_status)
        self._cache: deque[_CacheEntry] = deque(maxlen=contract.idempotency.cache_entries)
        self._idem_commands = set(contract.idempotency.commands)
        self._ack_msg_name, self._ack_codes = self._resolve_ack_meta(contract)

    @property
    def state(self) -> str:
        return self._state

    @property
    def status(self) -> dict[str, int]:
        return dict(self._status)

    def reset(self) -> None:
        self._parser.reset()
        self._state = self._sm.initial
        self._status = dict(self._sm.initial_status)
        self._cache.clear()

    def step(self, now_ms: int, data: bytes) -> tuple[bytes, int]:
        """Feed raw bytes at logical time `now_ms`, returning (response_bytes, next_wake_ms)."""
        parse_result = self._parser.feed(data, now_ms) if data else self._parser.expire(now_ms)
        out = bytearray()
        for frame in parse_result.frames:
            resp = self._handle_frame(frame.sequence, frame.opcode, frame.payload)
            if resp:
                out.extend(resp)
        deadline = self._parser.next_deadline_ms
        next_wake = UINT32_MAX if deadline is None else deadline
        return bytes(out), next_wake

    def _handle_frame(self, sequence: int, opcode: int, payload: bytes) -> bytes:
        msg_def = self._contract.messages_by_opcode.get(opcode)
        if msg_def is None or msg_def.kind != "command":
            return b""
        try:
            decoded = self._codec.decode(Frame(sequence=sequence, opcode=opcode, payload=payload))
        except CodecError:
            return b""

        # Observation command (e.g. QUERY_STATE -> STATUS).
        if msg_def.response == self._sm.observed_by:
            return self._codec.encode(self._sm.observed_by, sequence, self._status)

        is_idempotent = msg_def.name in self._idem_commands

        # Deduplication lookup happens strictly before state transition checks.
        if self._enable_dedup and is_idempotent:
            for entry in self._cache:
                if entry.sequence == sequence:
                    if entry.opcode == opcode and entry.payload == payload:
                        return entry.response_bytes
                    conflict_code = self._ack_codes[self._contract.idempotency.conflict_ack]
                    return self._codec.encode(self._ack_msg_name, sequence, {"code": conflict_code})

        tr = self._sm.find_transition(self._state, msg_def.name)
        if tr is None:
            reject_code = self._ack_codes[self._sm.default_reject_ack]
            response_bytes = self._codec.encode(self._ack_msg_name, sequence, {"code": reject_code})
        else:
            self._state = tr.to_state
            self._status[self._sm.state_field] = self._sm.state_code_map()[tr.to_state]
            if tr.effect_delta:
                self._status[self._sm.effect_counter_field] += tr.effect_delta
            for sf in tr.status_fields:
                if sf.from_request is not None:
                    val = decoded.fields[sf.from_request]
                    assert isinstance(val, int)
                    self._status[sf.field_name] = val
                elif sf.literal_value is not None:
                    self._status[sf.field_name] = sf.literal_value
            ack_code = self._ack_codes[tr.ack]
            response_bytes = self._codec.encode(self._ack_msg_name, sequence, {"code": ack_code})

        # FIFO cache: never reorder existing entries on hit; evict oldest when full.
        if self._enable_dedup and is_idempotent:
            self._cache.append(
                _CacheEntry(
                    sequence=sequence,
                    opcode=opcode,
                    payload=payload,
                    response_bytes=response_bytes,
                )
            )
        return response_bytes

    @staticmethod
    def _resolve_ack_meta(contract: Contract) -> tuple[str, dict[str, int]]:
        for msg in contract.messages.values():
            if (
                msg.kind == "command"
                and msg.response is not None
                and msg.response != contract.state_machine.observed_by
            ):
                ack_def = contract.messages[msg.response]
                code_field = next(f for f in ack_def.fields if f.name == "code")
                return ack_def.name, code_field.enum_map()
        raise ValueError("Contract does not define an ACK response message")
