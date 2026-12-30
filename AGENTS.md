# WireContract Repository Instructions

- Follow `docs/architecture.md` and `docs/adr/0001-deterministic-execution.md`.
- Preserve `v1alpha1` contract semantics.
- Keep the synchronous deterministic architecture (no `asyncio` or threads in core scheduling).
- Do not expand MVP scope without maintainer approval.
- Reproduce reported bugs before fixing them.
- Add focused regression tests for behavioral fixes.
- Never disable or silently skip required integration tests (especially `WC_REQUIRE_C_ADAPTER=1`).
- Keep Python and C protocol behavior strictly consistent (including `>= assembly_timeout_ms` expiry semantics).
- Run `ruff check .`, `ruff format --check .`, `mypy src/wirecontract`, and `pytest -q` before submitting a PR.
- Do not publish packages or create release tags without maintainer approval.
