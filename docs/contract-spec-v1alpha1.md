# Contract Specification (`v1alpha1`)

A `v1alpha1` contract defines a single framed binary protocol, its messages, retry policy, idempotency semantics, deterministic state machine, and test scenarios.

## Frame Format

```text
[magic] [length:u16 LE] [sequence:u16 LE] [opcode:u8] [payload:N bytes] [crc:u16 LE]
```

- `length` counts payload bytes only.
- `crc` uses `CRC-16/CCITT-FALSE` (poly `0x1021`, init `0xFFFF`, refin `false`, refout `false`, xorout `0x0000`, check `0x29B1` for `"123456789"`), little-endian, covering `length + sequence + opcode + payload`.

## Field Types

Supported primitive types in `v1alpha1`:

- Unsigned integers: `u8`, `u16`, `u32`
- Signed integers: `i8`, `i16`, `i32`
- Fixed-length raw bytes: `bytes` (requires `length`)

Optional constraints: `min`, `max`, `enum` (mapping names to integer values).

## Core Semantics

- Deduplication lookup happens **before** state machine transition checks.
- Duplicate `(sequence, opcode, payload)` replays the cached response (including rejection ACKs such as `INVALID_STATE`).
- Same `sequence` with different opcode or payload returns `conflict_ack` (`SEQ_CONFLICT`).
- Non-OK ACKs are treated as valid responses and are **not** retried.
- If all attempts time out, the device state is marked unknown.
- Every declared fault rule in a scenario must actually trigger, otherwise the scenario fails.
