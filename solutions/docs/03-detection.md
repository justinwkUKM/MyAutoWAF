# Solution 3 · Decide when to raise an alert

- **Lesson:** [3. Decide when to raise an alert](../../lessons/03-detection.md)
- **Reference code:** [`myautowaf/detector.py`](../../myautowaf/detector.py)
- **Lab files:** [`solutions/lab/demo.py`](../lab/demo.py), [`solutions/lab/test_demo.py`](../lab/test_demo.py)
- **Tests:** `test_stage3_detector_boundaries_and_guards`, `test_stage3_incident_grouping_cap_and_overlap` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Explicit pre-division guards:** `evaluate_window()` checks in strict order: incomplete window (`INCOMPLETE`) → empty window (`QUIET`) → missing/zero baseline (`NEEDS_BASELINE`) → compound rule (`total >= 3 * baseline and errors / total >= 0.5`). Both comparisons are inclusive (`>=`).
- **30-minute incident cap:** `group_candidates()` sorts by `(zone, pattern, window_start)` and links strictly consecutive 10-minute windows up to `max_windows=3`. A fourth consecutive window starts a fresh incident.
- **Changed-group overlap rule:** If a campaign rotates its `group_key` (or it is unknown), candidates merge only when they share at least 2 anomalous `(method, route)` pairs—explicitly excluding `/unmatched` placeholders—and the same dominant error class. Every merge records its `merge_reasons` for auditability.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage3
```

## Scope note

Run `solutions/lab/demo.py` and `solutions/lab/test_demo.py` against the local PostgreSQL container from Stage 1 to verify the SQL + Python integration end to end.
