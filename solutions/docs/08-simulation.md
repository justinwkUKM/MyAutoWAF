# Solution 8 · Simulate a temporary rule

- **Lesson:** [8. Simulate a temporary rule](../../lessons/08-simulation.md)
- **Reference code:** [`myautowaf/simulator.py`](../../myautowaf/simulator.py)
- **Tests:** `test_stage8_simulator_expiry_rollback_stop_and_restart` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Half-open `[start_minute, expiry_minute)` lifecycle:** `is_active()` returns `True` only when `start_minute <= minute < expiry_minute`, `history_complete` is `True`, the rule has not been retired at or before `minute`, and no global stop is active at or before `minute`.
- **Per-zone capacity cap:** `activate()` enforces `max_active_per_zone` independently per site—deferring a second `shop.test` rule (`deferred_capacity`) while still permitting a qualifying `docs.test` rule.
- **Persistent state across restarts:** `trigger_global_stop()` retires all currently active rules with a `retired_at_minute` timestamp, and `snapshot()` / `restore()` round-trip the full rule table, event log, and `seen_transition_ids`. Calling `clear_global_stop()` allows future activations without ever resurrecting previously retired rules.

The simulator now accepts a `decision` instead of caller-supplied rule and zone strings. Pass the reviewed replay to `evaluate_policy`, then pass its decision to `activate`. See [the capstone](../../myautowaf/capstone.py) for the complete call sequence. Each rule name identifies one simulation lifetime.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage8
```

## Scope note

This simulator is strictly offline and operates on event-clock minutes rather than wall-clock time so replaying the same timeline always produces identical results.
