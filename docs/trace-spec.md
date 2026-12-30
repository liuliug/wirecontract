# Trace Specification (`v1alpha1`)

Each trace JSON file records:

- `trace_version`: `"v1alpha1"`
- `contract_sha256`: SHA-256 hex digest of the canonical contract JSON
- `contract_snapshot`: normalized contract data allowing standalone `replay`
- `transport`: `"virtual" | "subprocess" | "serial" | "fuzz"`
- `time_mode`: `"virtual" | "monotonic"`
- `seed`: integer seed (if applicable)
- `scenarios`: list of scenario execution records, each with:
  - `scenario`: scenario ID
  - `faults`: exact fault plan
  - `events`: ordered list of `tx`, `rx`, `fault`, `timeout`, `parse_issue`, `state_assert` entries using logical `time_ms`
  - `result`: `"passed" | "failed" | "error"`
  - `failure`: structured failure object (when failed or errored)
  - `requests`, `retries`, `attempts`: summary counters

Non-deterministic metadata (PID, wall-clock duration) is omitted from normalized comparisons.
