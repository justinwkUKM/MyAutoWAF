# Solution 10 · Connect incidents across time

Follow [Lesson 10](../../lessons/10-incident-links.md), then inspect [the link store](../../myautowaf/links.py) and [the candidate grouper](../../myautowaf/detector.py).

1. Group the four consecutive windows. The three-window cap keeps the last window in a separate incident.
2. Require the same zone, two distinct shared anomalous routes after excluding `/unmatched`, and a known matching error class. A matching fingerprint alone earns no link.
3. Store the relationship with the evidence and an expiry. A repeated or reversed pair reuses the active link without resetting the clock. At 10:39:59 the link is still unknown. At 10:40 it is active. At 16:40 it expires.

```bash
python3 -m pytest -q tests/test_reference.py -k lesson10
```

The reference store serializes plain records for the offline lab. The optional [PostgreSQL exercise](../../deployment/incident_links.sql) uses the isolated Lesson 9A database. Compose checks that a repeated load and a real database restart preserve exactly one row.
