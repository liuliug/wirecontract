# Transport Specification

## Interface

Every transport implements:

- `clock`: `Clock` (`now_ms()`, `wait_until(deadline_ms)`)
- `open()`
- `send(data: bytes)`
- `recv(deadline_ms: int) -> bytes | None`
- `close()`

`recv()` returns non-empty bytes arriving at or before `deadline_ms`, or `None` after reaching `deadline_ms`.

## Subprocess Bridge (`SubprocessTransport`)

To avoid newline/null-byte issues with binary wire data, the host communicates with a target executable over binary `stdin`/`stdout` using length-prefixed frames:

- **Host -> Target:** `[virtual_time_ms:u32 LE][chunk_length:u16 LE][raw_wire_bytes]`
- **Target -> Host:** `[next_wake_ms:u32 LE][response_length:u16 LE][raw_wire_bytes]`

`chunk_length == 0` advances the target's logical clock and lets it process parser assembly timeouts. `next_wake_ms == UINT32_MAX` indicates no pending timer.

On Windows, the C target sets `stdin` and `stdout` to `_O_BINARY`. Diagnostic logs go strictly to `stderr`.
