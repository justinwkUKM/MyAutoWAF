# Solution 13 · Reconstruct a decision

Run [Lesson 13](../../lessons/13-capstone.md) after the benchmark. [The capstone](../../myautowaf/capstone.py) selects a reviewed incident with a corroborated continuation. The earlier incident supplies the replay counts. The later one supplies the link at 10:40.

1. Read `decision.replay` in each saved case. The zone, incident, version, interval and observations identify what the reviewer saw. Inspect the rule conditions and exact gate counts.
2. Follow the matching audit entry through [policy evaluation](../../myautowaf/policy.py) into [simulation](../../myautowaf/simulator.py). The narrow case has a rollback at minute 12. The site-wide case has a refused activation and an empty rule table.
3. Verify in a fresh process. The verifier reloads both stores, recomputes the case with template fallback, compares all other fields, and retries rollback to check idempotence. Preserve the original scorecard during verification because it contains measured timings.

```bash
python3 -m pytest -q tests/test_integration.py -k capstone
```

The tests run each path in separate processes and check that changing a saved count causes verification to fail. Only synthetic data is used.
