# Solution 6 · Measure whether ranking helps

- **Lesson:** [6. Measure whether ranking helps](../../lessons/06-ranking.md)
- **Reference code:** [`myautowaf/ranking.py`](../../myautowaf/ranking.py)
- **Tests:** `test_stage6_ranking_and_chronological_split` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **End-to-end recall denominator:** `evaluate_ranking()` slices `ranking[:budget]` for the fixed daily review cap and computes recall against *all* `actual_incidents`—including upstream misses like incident `F` that never entered the queue.
- **Zero-division guards:** Returns `None` (displayed as `N/A`) for precision when `reviewed == 0` and for recall when `actual_incidents` is empty, avoiding runtime errors on quiet days.
- **Boundary-quarantining chronological split:** `chronological_split()` assigns each `IncidentSpan` strictly to `train`, `validation`, or `test` and moves any incident crossing `val_start` or `test_start` into `quarantined` so no incident leaks across splits.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage6
```

## Scope note

Use `python3 scripts/generate_traffic.py --days 21 --seed 42` to generate multi-week data when training a `scikit-learn` logistic regression ranker for the Stage 6 build assignment.
