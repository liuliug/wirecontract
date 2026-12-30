# WireContract Architecture

## Layered Design

1. **Contract Layer** (`models.py`, `schema.py`, `schemas/v1alpha1.schema.json`):
   Parses YAML safely (rejecting duplicate keys), validates structure with JSON Schema Draft 2020-12, and enforces semantic invariants (unique opcodes, field bounds, valid state transitions, non-empty references).
2. **Wire Layer** (`codec.py`, `parser.py`):
   `FrameCodec` encodes/decodes structured messages and frames with explicit little-endian serialization and CRC-16/CCITT-FALSE. `StreamParser` handles arbitrary chunking, coalesced frames, leading noise, payload bytes matching magic, CRC errors, and assembly timeouts with a bounded buffer.
3. **Time & Transport Layer** (`clock.py`, `faults.py`, `transport/`):
   A synchronous `Clock` and `Transport` protocol decouples the test runner from `VirtualLoopback`, `SubprocessTransport` (C99 bridge), and `SerialTransport` (`pyserial`). `FaultInjectingTransport` wraps transports with a deterministic `heapq` event queue operating on raw byte chunks.
4. **Verification Layer** (`state.py`, `runner.py`, `reference.py`):
   `ContractRunner` executes one in-flight request at a time, enforces ACK matching, retries with identical bytes and sequence numbers on timeout, tracks model expectations separately from real `STATUS` observations, and treats fully lost ACKs as unknown device state.
5. **Observability & CLI Layer** (`trace.py`, `report.py`, `replay.py`, `fuzz.py`, `cli.py`):
   Produces deterministic JSON traces (embedding normalized contract snapshot and fault plan), JUnit XML reports, replay execution, and seeded parser fuzzing.
