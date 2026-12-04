# Contributing to Oresme

Setup: `python -m venv .venv && .venv/bin/pip install -e ".[dev,cad,sim]" && .venv/bin/oresme doctor`

Tests: run per file, never the whole suite in one process (FEA tests can segfault):
`for f in tests/test_*.py; do .venv/bin/python -m pytest $f -q; done`

What to contribute
- Checks/gates: add to `src/oresme/harness` with a test that fails on a known-bad input.
- Data (actuators, materials, parts): every value needs a source URL or datasheet ref; unsourced values must be flagged `UNVERIFIED`.
- Designs: add a directory to a registry with `manifest.json` (schema in `src/oresme/registry.py`), run `oresme registry validate <dir>`. Claim only what gates support; `unproven` must be filled in honestly.
- Benchmarks: follow the frozen-source protocol in `docs/DISTRIBUTION.md`.

Rules: no copied third-party CAD/datasheet text without a compatible license; no secrets or API keys; `src/` ships, `lab/` does not.
