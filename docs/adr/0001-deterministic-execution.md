# ADR 0001: Deterministic Execution and Synchronous Single-Request Scheduling

- **Status:** Accepted
- **Date:** 2026-12-31

## Context

Embedded binary protocol bugs—such as duplicate command execution after a lost ACK, partial-frame deadlocks, and off-by-one retry logic—are notoriously hard to reproduce when tests rely on wall-clock `time.sleep()`, asynchronous race conditions, or physical UART timing.

## Decision

1. Use a **synchronous `Transport` and `Clock` interface** (no `asyncio` or threads in the core engine).
2. Advance virtual time directly to the next scheduled event (`VirtualClock` + `heapq` keyed by `(due_time_ms, insertion_order)`).
3. Enforce **at most one in-flight request** in `v1alpha1`.
4. Inject faults on **raw transport byte chunks**, never on pre-parsed `Frame` objects, so frame parsing and recovery logic are actually exercised.
5. Give responses arriving exactly at `deadline_ms` precedence over timeout expiration.
6. Keep wall-clock timeouts strictly as anti-hang guards for subprocess/serial I/O, excluded from logical timestamps and trace comparisons.

## Consequences

- Virtual and C-subprocess test runs are fast, repeatable, and deterministic across OSes.
- Real serial hardware runs use `MonotonicClock` and cannot guarantee strict determinism; this distinction is documented clearly in reports and docs.
- Concurrent pipelined protocols are deferred until a concrete user need justifies a future contract version.
