"""Binary frame encoding/decoding and CRC-16/CCITT-FALSE implementation."""

from __future__ import annotations

import struct
from collections.abc import Mapping
from dataclasses import dataclass

from wirecontract.errors import CodecError
from wirecontract.models import FIELD_SPECS, Contract, FieldDef, MessageDef


def crc16_ccitt_false(data: bytes) -> int:
    """Compute CRC-16/CCITT-FALSE (poly=0x1021, init=0xFFFF, no reflection, xorout=0)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (((crc << 1) ^ 0x1021) & 0xFFFF) if (crc & 0x8000) else ((crc << 1) & 0xFFFF)
    return crc


@dataclass(frozen=True)
class Frame:
    sequence: int
    opcode: int
    payload: bytes


@dataclass(frozen=True)
class Message:
    name: str
    sequence: int
    fields: Mapping[str, int | bytes]


class FrameCodec:
    """Converts between typed protocol messages and raw binary frames."""

    def __init__(self, contract: Contract) -> None:
        self._contract = contract
        self._by_opcode = contract.messages_by_opcode

    def encode_frame(self, sequence: int, opcode: int, payload: bytes) -> bytes:
        if not (0 <= sequence <= 0xFFFF):
            raise CodecError(f"Sequence out of u16 range: {sequence}")
        if not (0 <= opcode <= 0xFF):
            raise CodecError(f"Opcode out of u8 range: {opcode}")
        if len(payload) > self._contract.frame.max_payload:
            raise CodecError(
                f"Payload length {len(payload)} exceeds max_payload "
                f"{self._contract.frame.max_payload}"
            )
        body = struct.pack("<HHB", len(payload), sequence, opcode) + payload
        crc = crc16_ccitt_false(body)
        return self._contract.frame.magic + body + struct.pack("<H", crc)

    def encode(
        self,
        name: str,
        sequence: int,
        fields: Mapping[str, int | bytes],
    ) -> bytes:
        msg_def = self._contract.messages.get(name)
        if msg_def is None:
            raise CodecError(f"Unknown message: '{name}'")
        payload = self._pack_fields(msg_def, fields)
        return self.encode_frame(sequence, msg_def.opcode, payload)

    def decode(self, frame: Frame) -> Message:
        msg_def = self._by_opcode.get(frame.opcode)
        if msg_def is None:
            raise CodecError(f"Unknown opcode: 0x{frame.opcode:02X}")
        fields = self._unpack_fields(msg_def, frame.payload)
        return Message(name=msg_def.name, sequence=frame.sequence, fields=fields)

    def _pack_fields(self, msg_def: MessageDef, fields: Mapping[str, int | bytes]) -> bytes:
        expected_names = {f.name for f in msg_def.fields}
        if set(fields) != expected_names:
            raise CodecError(
                f"Message '{msg_def.name}' expected fields {sorted(expected_names)}, "
                f"got {sorted(fields)}"
            )
        chunks: list[bytes] = []
        for fdef in msg_def.fields:
            val = fields[fdef.name]
            if fdef.field_type == "bytes":
                if not isinstance(val, bytes) or len(val) != fdef.length:
                    raise CodecError(
                        f"Field '{msg_def.name}.{fdef.name}' must be bytes of length {fdef.length}"
                    )
                chunks.append(val)
            else:
                if not isinstance(val, int) or isinstance(val, bool):
                    raise CodecError(f"Field '{msg_def.name}.{fdef.name}' must be an integer")
                self._check_int_constraints(msg_def.name, fdef, val)
                fmt = FIELD_SPECS[fdef.field_type][0]
                chunks.append(struct.pack(fmt, val))
        return b"".join(chunks)

    def _unpack_fields(self, msg_def: MessageDef, payload: bytes) -> dict[str, int | bytes]:
        if len(payload) != msg_def.payload_size:
            raise CodecError(
                f"Message '{msg_def.name}' expected payload size {msg_def.payload_size}, "
                f"got {len(payload)}"
            )
        offset = 0
        fields: dict[str, int | bytes] = {}
        for fdef in msg_def.fields:
            width = fdef.byte_width
            raw = payload[offset : offset + width]
            offset += width
            if fdef.field_type == "bytes":
                fields[fdef.name] = raw
            else:
                fmt = FIELD_SPECS[fdef.field_type][0]
                value = struct.unpack(fmt, raw)[0]
                assert isinstance(value, int)
                self._check_int_constraints(msg_def.name, fdef, value)
                fields[fdef.name] = value
        return fields

    @staticmethod
    def _check_int_constraints(msg_name: str, fdef: FieldDef, value: int) -> None:
        _, _, type_min, type_max = FIELD_SPECS[fdef.field_type]
        if value < type_min or value > type_max:
            raise CodecError(f"Field '{msg_name}.{fdef.name}' value {value} out of type range")
        if fdef.min_value is not None and value < fdef.min_value:
            raise CodecError(f"Field '{msg_name}.{fdef.name}' value {value} < {fdef.min_value}")
        if fdef.max_value is not None and value > fdef.max_value:
            raise CodecError(f"Field '{msg_name}.{fdef.name}' value {value} > {fdef.max_value}")
        if fdef.enum and value not in fdef.enum_map().values():
            raise CodecError(f"Field '{msg_name}.{fdef.name}' value {value} not in allowed enum")
