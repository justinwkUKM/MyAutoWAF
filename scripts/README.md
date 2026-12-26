# Synthetic traffic generator

`generate_traffic.py` produces deterministic, allowlisted HTTP telemetry for `shop.test` and `docs.test` using only the Python standard library.

## Usage

```bash
python3 scripts/generate_traffic.py --days 8 --seed 42 --out-dir generated
```

For multi-week ML ranking splits in [Stage 6](../lessons/06-ranking.md), pass `--days 21`. One explicit split uses days 1–7 for training, 8–14 for validation, and 15–21 for testing. Each period includes independently identified scenarios and normal traffic. Evaluate on more varied data before drawing conclusions about a model.

## Output files

| File | Purpose |
| --- | --- |
| `events.jsonl` | Allowlisted telemetry (`zone`, `event_id`, `ts`, `method`, `route`, `status`, `duration_ms`, `client_id`, `asn`, `ja4`, `browser_family`, `verified_bot`). No bodies, cookies, raw queries, or auth headers. |
| `labels.jsonl` | Separate grading key (`zone`, `event_id`, `incident_id`, `label`). Keep this out of detection features. |
| `windows.jsonl` | Collector receipts for each zone and ten-minute UTC window. Zero means known empty. A missing row means unknown coverage. |
| `deployments.jsonl` | Trusted deployment and maintenance records (`record_id`, `zone`, `ts`, `event_type`, `route`, `source`, `summary`), stored separately from `labels.jsonl` for Lesson 11+. |
| `manifest.json` | Run metadata and row counts by zone and scenario label. |

## Included scenarios

- **`promotion`** — High volume on `shop.test` with low errors and diverse clients (should not raise a high-severity alert).
- **`broken_deploy`** — High 404/500 rate on `/products/{id}` across ordinary visitors (tests benign-cause caution).
- **`verified_crawler`** — High volume on `docs.test` with `verified_bot: true` (tests the zero-verified-bot replay gate).
- **`route_scan`** — Four consecutive windows on `shop.test` with a mid-campaign JA4 pivot (tests 30-minute incident splitting and overlap merging).
- **`credential_stuffing`** — Concentrated `POST /login` and `POST /password-reset` burst on `shop.test` (ideal narrow rule candidate for Stage 4 replay).
- **`mix_shift`** — Sudden ASN/JA4 traffic-share shift with elevated errors on `docs.test`.
