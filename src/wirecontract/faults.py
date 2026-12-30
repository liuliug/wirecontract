"""Deterministic raw-chunk fault injection rules and transformation helpers."""

from __future__ import annotations

from dataclasses import dataclass

from wirecontract.models import FaultDirection, FaultRule


@dataclass(frozen=True)
class ScheduledChunk:
    due_ms: int
    data: bytes


@dataclass(frozen=True)
class FaultEvent:
    time_ms: int
    direction: FaultDirection
    nth: int
    action: str
    rule_index: int


def apply_fault_rules(
    direction: FaultDirection,
    nth: int,
    data: bytes,
    now_ms: int,
    rules: tuple[FaultRule, ...],
) -> tuple[list[ScheduledChunk], list[FaultEvent]]:
    """Apply matching fault rules to one original delivery unit.

    Duplicate copies are generated inside this call and never re-matched against rules.
    """
    matching = [
        (idx, rule)
        for idx, rule in enumerate(rules)
        if rule.direction == direction and rule.nth == nth
    ]
    if not matching:
        return [ScheduledChunk(due_ms=now_ms, data=data)], []

    chunks: list[ScheduledChunk] = [ScheduledChunk(due_ms=now_ms, data=data)]
    events: list[FaultEvent] = []

    for rule_idx, rule in matching:
        events.append(
            FaultEvent(
                time_ms=now_ms,
                direction=direction,
                nth=nth,
                action=rule.action,
                rule_index=rule_idx,
            )
        )
        if rule.action == "drop":
            chunks = []
            break
        if rule.action == "delay":
            assert rule.delay_ms is not None
            chunks = [ScheduledChunk(due_ms=c.due_ms + rule.delay_ms, data=c.data) for c in chunks]
        elif rule.action == "duplicate":
            assert rule.copies is not None and rule.spacing_ms is not None
            expanded: list[ScheduledChunk] = []
            for c in chunks:
                expanded.append(c)
                for copy_i in range(1, rule.copies + 1):
                    expanded.append(
                        ScheduledChunk(due_ms=c.due_ms + copy_i * rule.spacing_ms, data=c.data)
                    )
            chunks = expanded
        elif rule.action == "flip":
            assert rule.offset is not None and rule.mask is not None
            flipped: list[ScheduledChunk] = []
            for c in chunks:
                buf = bytearray(c.data)
                if 0 <= rule.offset < len(buf):
                    buf[rule.offset] ^= rule.mask
                flipped.append(ScheduledChunk(due_ms=c.due_ms, data=bytes(buf)))
            chunks = flipped
        elif rule.action == "truncate":
            assert rule.keep is not None
            chunks = [ScheduledChunk(due_ms=c.due_ms, data=c.data[: rule.keep]) for c in chunks]
        elif rule.action == "noise":
            assert rule.noise_bytes is not None
            chunks = [
                ScheduledChunk(due_ms=c.due_ms, data=rule.noise_bytes + c.data) for c in chunks
            ]

    return chunks, events
