# MyAutoWAF Reference Solutions

This branch contains reference implementations and an automated verification suite for the [MyAutoWAF learning project](../README.md).

## Contents

- `solutions/lab/` — The runnable Stage 1–4 lab files (`compose.yaml`, `tutorial.sql`, `demo.py`, `test_demo.py`, `replay.sql`).
- `myautowaf/` — Pure-Python reference modules covering the core algorithms and safety invariants from Stages 1–8:
  - `importer.py` — Stage 1 allowlist sanitization, validation, and idempotent `(zone, event_id)` import receipts.
  - `baselines.py` — Stage 2 half-open UTC bucketing, median, MAD, and historical completeness checks.
  - `detector.py` — Stage 3 boundary-safe detection and 30-minute incident grouping.
  - `replay.py` — Stage 4 multi-attribute rule replay with exact unrounded safety gates.
  - `review.py` — Stage 5 zone-scoped access control, append-only audit log, and idempotent notification keys.
  - `ranking.py` — Stage 6 precision/recall at fixed review budgets and leak-free chronological splits.
  - `explanations.py` — Stage 7 dual-reviewer voting matrix and strict schema/evidence verification with fallback.
  - `simulator.py` — Stage 8 offline `[start, end)` rule simulator with expiry, rollback, per-zone limits, and persistent global stop.
- `tests/test_reference.py` — Full `pytest` suite testing every stage invariant plus an end-to-end pipeline check against `scripts/generate_traffic.py`.

## Run the test suite

```bash
PYTHONPATH=. pytest -q
```
