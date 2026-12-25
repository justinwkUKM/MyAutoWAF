# Solution 2 · Learn what normal looks like

- **Lesson:** [2. Learn what normal looks like](../../lessons/02-baselines.md)
- **Reference code:** [`myautowaf/baselines.py`](../../myautowaf/baselines.py)
- **Tests:** `test_stage2_half_open_windows_and_mad` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Half-open `[start, end)` UTC buckets:** `floor_to_window()` converts timestamps to UTC and floors minutes to 10-minute boundaries so `10:09:59` lands in `10:00` and `10:10:00` opens `10:10`. No boundary event is ever double-counted.
- **Missing gaps stay `None`, never `0`:** `compute_baseline()` filters out `None` observations before computing the median and median absolute deviation (MAD). An import outage reduces the sample count instead of dragging the baseline downward.
- **Minimum history gate:** Requires at least `min_complete_samples=5` complete windows before marking `Baseline.sufficient = True`, so incomplete histories are held back explicitly.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage2
```

## Scope note

In the full PostgreSQL build, persist window counts in `traffic_windows` and medians/MADs in `traffic_baselines` per `(zone, route, time_of_day)` and recompute affected windows when delayed events arrive.
