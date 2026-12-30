# Changelog

All notable changes to WireContract are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `v1alpha1` YAML contract loader with duplicate-key rejection, JSON Schema (Draft 2020-12) validation, and semantic checks.
- Standard little-endian binary frame codec (`FrameCodec`) and bounded streaming parser (`StreamParser`) with CRC-16/CCITT-FALSE verification and assembly timeout recovery.
- Deterministic `VirtualClock`, `VirtualLoopback`, `FaultInjectingTransport`, `SubprocessTransport`, and optional `SerialTransport`.
- Fault injection engine supporting `drop`, `delay`, `duplicate`, `flip`, `truncate`, and `noise`.
- Single-in-flight `ContractRunner` verifying ACK matching, retries with sequence reuse, idempotency, conflict rejection, invalid state transitions, and real device status fields.
- CLI commands: `validate`, `run`, `replay`, `fuzz`, and `--version`.
- Trace JSON and JUnit XML reporting.
- Standalone ISO C99 reference adapter (`c_adapter/`) with a normal build and an intentionally defective `wc_device_no_dedup` variant to prove WireContract catches duplicate-execution bugs.
- Cross-language golden test vectors (`tests/fixtures/golden_frames.json`).
