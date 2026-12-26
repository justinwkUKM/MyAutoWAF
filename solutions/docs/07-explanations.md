# Solution 7 · Check an AI explanation

- **Lesson:** [7. Check an AI explanation](../../lessons/07-explanations.md)
- **Reference code:** [`myautowaf/explanations.py`](../../myautowaf/explanations.py)
- **Tests:** `test_stage7_voting_and_explanation_guard` in [`tests/test_reference.py`](../../tests/test_reference.py)

## Key design decisions

- **Explicit 3×3 voting matrix:** `route_dual_review()` covers all nine ordered pairs of `(alert, benign, abstain)`. Only `("alert", "alert")` proceeds to `"explain"` and `("benign", "benign")` to `"record_benign"`. All six disagreements and `("abstain", "abstain")` route to `"escalate_human"`.
- **Strict schema and integer type checks:** `validate_counts_answer()` checks exact key sets (rejecting extra fields like `"action": "block"`), exact `type(v) is int` (rejecting floats like `100.0` and booleans), `errors <= requests`, and exact equality with stored evidence.
- **Enforceable nonempty citations & authoritative fallback:** `build_grounded_explanation()` requires a nonempty `cited_evidence_ids` set where every cited `EvidenceRecord` matches the exact `(zone, incident_id, evidence_version)` and supports the claimed counts. Missing (`None`), empty (`set()`), unrelated, or unsupported citations all render the stored template with `source="fallback"` and explicit `failed_checks`.

## Verify

```bash
PYTHONPATH=. pytest -q tests/test_reference.py -k stage7
```

## Scope note

For the Stage 7 build assignment, connect two local Ollama reviewer prompts to `route_dual_review()` and `build_grounded_explanation()` and persist verdicts and model versions in `ai_investigations`.
