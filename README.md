# WireContract

A deterministic contract and regression testing toolkit for embedded binary communication protocols.

Define your frame format, messages, retry/idempotency rules, state machine, and fault scenarios once in YAML (`v1alpha1`). Run the exact same contract against:

- a built-in **virtual reference device** (deterministic, zero hardware, zero sleeps),
- an isolated **C99 firmware adapter** over a length-prefixed subprocess bridge, or
- a **real serial device** via `pyserial`.

> **Core invariant:** When a command succeeds on the device but its ACK is dropped, the host retries with the same sequence number. The device must replay the cached ACK **without executing the side effect a second time**.

## Status

Early development (`0.1.0.dev0`). APIs and `v1alpha1` contract format may evolve before `1.0.0`.
Hardware validation on physical serial devices is run separately from automated CI.

## Quick Start (5 Minutes)

Install in editable mode with development and serial extras:

```bash
python -m pip install -e ".[dev,serial]"
```

Validate the example contract:

```bash
wirecontract validate examples/power_switch/contract.yaml
```

Run all deterministic scenarios against the virtual device and write reports:

```bash
wirecontract run examples/power_switch/contract.yaml \
  --transport virtual \
  --trace build/trace.json \
  --junit build/junit.xml
```

Replay a recorded scenario trace against the target:

```bash
wirecontract replay build/trace.json --transport virtual --scenario lost_ack
```

Fuzz the streaming parser deterministically:

```bash
wirecontract fuzz examples/power_switch/contract.yaml \
  --seed 42 \
  --cases 200 \
  --trace build/fuzz.json
```

## Cross-Language C99 Reference Adapter

Build both the conforming reference device (`wc_device`) and the intentionally defective variant with deduplication disabled (`wc_device_no_dedup`):

```bash
cmake -S c_adapter -B build/c_adapter -DCMAKE_BUILD_TYPE=Release
cmake --build build/c_adapter --config Release
```

Run the same contract against the C binary (on Windows multi-config generators, use `build/c_adapter/Release/wc_device.exe`):

```bash
wirecontract run examples/power_switch/contract.yaml \
  --transport subprocess \
  --target build/c_adapter/wc_device
```

Running against `wc_device_no_dedup` must fail the `lost_ack` scenario (exit code `1`) because `apply_count` increments twice for the retried `SET_LEVEL`.

## CLI Exit Codes

| Code | Meaning |
| ---- | ------- |
| `0`  | All tests/validations passed |
| `1`  | Contract assertion failure |
| `2`  | Argument, YAML, or schema validation error |
| `3`  | Transport, subprocess, or runtime infrastructure error |

## Documentation

- [Architecture](docs/architecture.md)
- [ADR 0001: Deterministic Execution](docs/adr/0001-deterministic-execution.md)
- [Contract Spec v1alpha1](docs/contract-spec-v1alpha1.md)
- [Transport Spec](docs/transport-spec.md)
- [Trace Spec](docs/trace-spec.md)
- [Roadmap](docs/roadmap.md)

## License

Apache-2.0. See [LICENSE](LICENSE).
