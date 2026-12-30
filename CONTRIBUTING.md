# Contributing to WireContract

Thank you for helping improve WireContract!

## Development Setup

```bash
python -m pip install -e ".[dev,serial]"
```

## Checks Before Opening a PR

```bash
ruff check .
ruff format --check .
mypy src/wirecontract
pytest -q -m "not requires_c"
```

If you modify protocol framing, codecs, transports, or `c_adapter/`, also build and test the C99 reference adapter:

```bash
cmake -S c_adapter -B build/c_adapter -DCMAKE_BUILD_TYPE=Release
cmake --build build/c_adapter --config Release
pytest tests/integration/test_c_adapter.py -q
```

## Design Principles

- Keep the core engine deterministic, synchronous, and dependency-light.
- Avoid speculative abstractions; add features tied to real protocol faults or compatibility gaps.
- Validate both sides of the wire independently using `tests/fixtures/golden_frames.json` and the C99 adapter.
- Do not add `eval()`, arbitrary command execution from YAML/traces, or real `time.sleep()` waits in virtual clock tests.
