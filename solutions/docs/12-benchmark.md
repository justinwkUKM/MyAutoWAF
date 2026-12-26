# Solution 12 · Read the measured scorecard

Run [Lesson 12](../../lessons/12-benchmark.md) here. Skip the separate checkout step.

1. [Dataset.detect](../../myautowaf/lab.py) builds candidates from request telemetry. Each configuration starts from the same windows. Rank by the largest network error count, preserving chronological order on ties.
2. [The grader](../../myautowaf/benchmark.py) associates held-out events with labeled campaigns only when scoring. A 40-minute campaign contributes two incidents. Each campaign contributes once to campaign recall. A reviewed alert without a labeled incident contributes to false alerts per zone per day.
3. Reject configurations with observed harm or safety overrides. Compare validation recall, campaign recall, false alerts and finally complexity. Carry the selected name into the test report. Investigation time and per-request timings are local measurements. No timing threshold influences the winner.

```bash
python3 -m pytest -q tests/test_integration.py -k 'scorecard or budget'
```

The regression checks change the review budget and remove the observed error signal while preserving the labels. Both changes affect recall. Fixed percentile samples live in [the reference tests](../../tests/test_reference.py).
