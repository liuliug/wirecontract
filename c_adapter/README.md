# C99 Reference Adapter

Standalone ISO C99 implementation of the `examples/power_switch/contract.yaml` protocol with zero third-party dependencies.

Two binaries are built:

- `wc_device` — conforming device with fixed-capacity FIFO deduplication cache.
- `wc_device_no_dedup` — intentionally defective test variant compiled with `-DWC_DISABLE_DEDUP=1` to verify that WireContract catches duplicate-execution bugs on `lost_ack`.

## Build

```bash
cmake -S c_adapter -B build/c_adapter -DCMAKE_BUILD_TYPE=Release
cmake --build build/c_adapter --config Release
```

## Bridge Protocol

Binary `stdin`/`stdout` length-prefixed framing:

- Host → Target: `[virtual_time_ms:u32 LE][chunk_length:u16 LE][raw_wire_bytes]`
- Target → Host: `[next_wake_ms:u32 LE][response_length:u16 LE][raw_wire_bytes]`

`chunk_length == 0` advances logical time to flush assembly timeouts. `next_wake_ms == 0xFFFFFFFF` indicates no pending timer. Diagnostic logs go to `stderr` only.
