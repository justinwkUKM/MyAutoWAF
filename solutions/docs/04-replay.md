# Solution 4 · Replay a proposed rule

- **Lesson:** [4. Replay a proposed rule](../../lessons/04-replay.md)
- **Reference code:** [`myautowaf/replay.py`](../../myautowaf/replay.py)
- **Lab files:** [`solutions/lab/replay.sql`](../lab/replay.sql)
- **Tests:** `test_stage4_exact_threshold_and_safety_gates`, `test_end_to_end_generated_credential_stuffing_replay` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Allowlisted rule fields only:** `CandidateRule` restricts conditions to `(method, route, asn, ja4, browser_family)` scoped to one `zone`, rejecting raw IP addresses or unsupported fields.
- **Exact integer math before display rounding:** Coverage uses `susp_hits * 100 >= len(susp) * 80` (≥80%) and historical impact uses `prior_hits * 10000 <= len(hist)` (≤0.01%). This catches edge cases like `1 / 9999`, which rounds to `0.01%` for display but exceeds the true limit.
- **All five safety gates + required coverage record:** `replay_rule()` has no fail-open `history_complete=True` default—callers must pass an explicit `HistoryCoverage` built via `build_history_coverage()`, distinguishing known-empty windows from missing gaps and requiring traffic on all 7 days with 0 missing windows. A rule is recommended only when coverage is proven, coverage ≥80%, historical impact ≤0.01%, zero current benign matches, and zero verified-bot matches. Failed rules return explicit `reasons` codes while leaving the incident intact.

## Replay inputs

Pass a `Case` with the zone, incident ID, evidence version and half-open incident interval. Build coverage from `window_counts` in the collector receipts. Older status-only inputs cannot prove the actual counts. The previous seven complete UTC dates supply 1,008 receipts. Missing, duplicate, out-of-zone or out-of-period rows withhold the rule. Only zero-count receipts prove an empty window.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k "stage4 or end_to_end"
```

## Scope note

`test_end_to_end_generated_credential_stuffing_replay` runs `replay_rule()` against an 8-day dataset from [`scripts/generate_traffic.py`](../../scripts/generate_traffic.py) to prove the narrow `(POST, ASN, JA4)` rule passes all gates with zero historical hits.
