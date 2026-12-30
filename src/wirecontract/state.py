"""Host-side expected state machine model used by ContractRunner."""

from __future__ import annotations

from collections.abc import Mapping

from wirecontract.models import Contract


class ProtocolStateModel:
    """Tracks the expected device state and observed STATUS fields."""

    def __init__(self, contract: Contract) -> None:
        self._contract = contract
        self._sm = contract.state_machine
        self._state = self._sm.initial
        self._status: dict[str, int] = dict(self._sm.initial_status)
        self._unknown = False
        self._ack_msg_name, self._ack_codes = self._resolve_ack_meta(contract)

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_unknown(self) -> bool:
        return self._unknown

    @property
    def ack_message_name(self) -> str:
        return self._ack_msg_name

    @property
    def expected_status(self) -> dict[str, int]:
        return dict(self._status)

    def mark_unknown(self) -> None:
        self._unknown = True

    def expected_ack_code(self, command: str) -> int:
        tr = self._sm.find_transition(self._state, command)
        ack_name = self._sm.default_reject_ack if tr is None else tr.ack
        return self._ack_codes[ack_name]

    def apply_command(self, command: str, fields: Mapping[str, int | bytes]) -> int:
        """Apply one non-duplicate command to the expected model and return expected ACK code."""
        tr = self._sm.find_transition(self._state, command)
        if tr is None:
            return self._ack_codes[self._sm.default_reject_ack]
        self._state = tr.to_state
        self._status[self._sm.state_field] = self._sm.state_code_map()[tr.to_state]
        if tr.effect_delta:
            self._status[self._sm.effect_counter_field] += tr.effect_delta
        for sf in tr.status_fields:
            if sf.from_request is not None:
                val = fields[sf.from_request]
                assert isinstance(val, int)
                self._status[sf.field_name] = val
            elif sf.literal_value is not None:
                self._status[sf.field_name] = sf.literal_value
        return self._ack_codes[tr.ack]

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
