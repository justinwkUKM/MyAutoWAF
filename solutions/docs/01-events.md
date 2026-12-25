# Solution 1 · Read and store web requests

- **Lesson:** [1. Read and store web requests](../../lessons/01-events.md)
- **Reference code:** [`myautowaf/importer.py`](../../myautowaf/importer.py)
- **Lab files:** [`solutions/lab/compose.yaml`](../lab/compose.yaml), [`solutions/lab/tutorial.sql`](../lab/tutorial.sql)
- **Tests:** `test_stage1_import_receipt_and_redaction` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Validate before checking duplicates:** Every incoming row is checked for a non-empty `zone`, an exact integer `event_id` (`type(event_id) is int`, rejecting booleans), and an HTTP `status` in `100..599`. Invalid rows are counted as `invalid` on every run—even on retries.
- **Composite identity `(zone, event_id)`:** Matches PostgreSQL’s `PRIMARY KEY (zone, event_id)` and `ON CONFLICT DO NOTHING` in `tutorial.sql`. Re-importing the same batch yields `inserted=0` while preserving exact duplicate and invalid counts in `ImportReceipt`.
- **Allowlist sanitization:** Stored rows are built strictly from `ALLOWED_FIELDS`, so sensitive fields (`cookie`, `authorization`, `body`, raw query strings) are stripped before storage rather than trying to maintain a denylist.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage1
```

## Scope note

`InMemoryEventStore` models the importer’s identity and redaction contract without needing PostgreSQL. For the full second-pass build, back the same interface with SQLAlchemy + Alembic in the `myautowaf` schema and add the loopback-only FastAPI observe-only proxy.
