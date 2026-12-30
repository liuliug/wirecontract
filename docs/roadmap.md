# Roadmap

## v0.1.0 (MVP)

- `v1alpha1` YAML contract schema + semantic validation
- Little-endian binary codec + bounded streaming parser with assembly timeout
- Deterministic virtual clock, `VirtualLoopback`, `FaultInjectingTransport`
- `SubprocessTransport` + standalone ISO C99 reference adapter (`wc_device` + `wc_device_no_dedup`)
- Optional `SerialTransport` (`pyserial`)
- `validate`, `run`, `replay`, `fuzz` CLI commands + Trace JSON & JUnit XML
- Cross-platform CI matrix (Ubuntu, Windows, macOS) + forced C adapter CI job

## v0.2.0

- Traffic recording and trace-to-scenario export
- Contract diff & backward-compatibility checking across versions
- `pytest` plugin fixtures

## v0.3.0+

- TCP / RS-485 transport adapters
- Additional framing options (big-endian defaults, alternative CRCs, COBS/SLIP)
- ESP-IDF and STM32 example adapters
- Hardware-in-the-loop (HIL) workflow templates
