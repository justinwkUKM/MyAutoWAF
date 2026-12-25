# Solution 5 · Review an incident

- **Lesson:** [5. Review an incident](../../lessons/05-review.md)
- **Reference code:** [`myautowaf/review.py`](../../myautowaf/review.py)
- **Tests:** `test_stage5_permissions_audit_and_notifications` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Separate read and review permissions per zone:** `ReviewService` enforces `readable_zones` on `get_incident()` and `reviewable_zones` on `submit_review()`. Unauthorized attempts raise `PermissionError` and log a separate `denied_access_events` record without leaking incident data.
- **Append-only audit log with idempotent submissions:** Decisions (`acknowledged`, `dismissed`, `reopened`, `simulation_approved`) are appended to `IncidentRecord.audit_log` and never overwrite earlier entries. Retrying the same `submission_id` returns the existing `AuditEntry` without creating a duplicate row.
- **Idempotent notification delivery:** `send_notification()` deduplicates by `(zone, incident_id, notification_type, destination)`, so retries to the same destination deliver once while a second destination still receives its alert.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage5
```

## Scope note

In the full-stack build, expose these operations behind FastAPI endpoints (`GET /detections/{id}`, `POST /detections/{id}/reviews`) with a React + Tailwind review screen and PostgreSQL `users`, `alerts`, and `audit_logs` tables.
