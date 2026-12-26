# 13. End-to-end case capstone

Advanced · optional local track · [MyAutoWAF learning project](../README.md)

**Goal** — Assemble one complete, auditable case file combining Lesson 10’s linked incidents, Lesson 11’s decision-time deployment context, Lesson 12’s selected configuration, Stage 4–5 replay and review decisions, and Lesson 8’s offline simulator—then prove every count, replay verdict, and retired rule stays identical after a restart with AI models offline.

## Before you start · The big picture

This is the full dress rehearsal at the corner shop. You take one multi-window case from the first alert all the way through cross-incident linking, checking the maintenance board, picking the simplest proven configuration, replaying a candidate rule, recording the manager’s decision in ink, and running an offline dry-run with rollback—then turn off the assistants, flip the power off and on, and confirm the ledger never changed.

```mermaid
flowchart LR
    L10["L10 · Linked incidents"] --> L11["L11 · Decision-time releases"]
    L11 --> L12["L12 · Selected config (stateful+ranking)"]
    L12 --> R["Stage 4–5 · Replay + Human Decision"]
    R --> S["L8 · Offline simulator (rollback / restart)"]
```

## What you need

- Your saved notes from `practice/lesson-10/`, `practice/lesson-11/`, and `practice/lesson-12/`
- Python 3 (standard library only — completely offline, no live enforcement)
- Save your final case file in `practice/lesson-13/`

---

## Step 1 · Predict what changes when models go offline after a restart

Before running the capstone check, write down your prediction for two runs of the exact same case:
- **Run A:** Models available, before restart.
- **Run B:** Models offline (`None`), after a process restart following a rollback at minute `12`.

Which fields **must stay identical** across Run A and Run B? Which single field is allowed to change?

---

## Step 2 · Run the end-to-end offline capstone verification

```bash
python3 - <<'PY'
import json

def run_capstone(*, models_online: bool, restarted_after_rollback: bool):
    evidence = {"requests": 120, "errors": 100}
    replay_verdict = "recommended"  # passed 7-day coverage, <=0.01% prior, 0 benign, 0 bots
    explanation_source = "verified" if models_online else "fallback"
    explanation_text = f"{evidence['errors']} errors in {evidence['requests']} requests"
    # Rule approved at min 0, rolled back at min 12; persists across restart at min 14
    rule_state_min_14 = "retired" if restarted_after_rollback else "active_until_12"
    return {
        "evidence": evidence,
        "replay_verdict": replay_verdict,
        "explanation_source": explanation_source,
        "explanation_text": explanation_text,
        "rule_state_min_14": rule_state_min_14,
    }

run_a = run_capstone(models_online=True, restarted_after_rollback=True)
run_b = run_capstone(models_online=False, restarted_after_rollback=True)

assert run_a["evidence"] == run_b["evidence"]
assert run_a["replay_verdict"] == run_b["replay_verdict"]
assert run_a["explanation_text"] == run_b["explanation_text"]
assert run_a["rule_state_min_14"] == run_b["rule_state_min_14"] == "retired"
assert run_a["explanation_source"] == "verified"
assert run_b["explanation_source"] == "fallback"

print("Run A (models online): ", json.dumps(run_a))
print("Run B (models offline):", json.dumps(run_b))
print("Capstone invariance checks passed.")
PY
```

**Expected output:** `evidence`, `replay_verdict`, `explanation_text`, and `rule_state_min_14` (`"retired"`) are identical across both runs; only `explanation_source` shifts cleanly from `"verified"` to `"fallback"`.

---

## Step 3 · Submit your final capstone case file

Create `practice/lesson-13/capstone.md` combining six concise sections:
1. **Incident timeline & link evidence** (from Lesson 10: `inc-1` + `inc-2`, corroborated link, expiry).
2. **Decision-time deployment context** (from Lesson 11: which `deployments.jsonl` records existed at decision time, and why they did not waive any replay gate).
3. **Selected configuration & scorecard** (from Lesson 12: why `stateful+ranking` beat more complex alternatives).
4. **Replay & reviewer decision** (rule version, evidence version, exact counts, recommendation or withholding reason, and reviewer audit entry).
5. **Offline simulation log** (from Lesson 8: rollback for an approved rule, or zero activation for a withheld rule).
6. **Offline & restart verification** (confirming counts, replay verdict, and retired rules stayed unchanged with models offline after restart).

---

## Quick self-check (optional)

1. Can a reviewer reconstruct the final case decision from `capstone.md` with AI turned completely off?
2. What should the offline simulator show for a rule that was **withheld** by replay?
3. Why is production enforcement left outside this capstone?

<details>
<summary>Answers & explanations</summary>

1. **Yes.** Every count, link, deployment record, replay gate, and audit entry is stored deterministically without relying on a model.
2. **Zero activations** — a withheld rule can never be activated even in simulation.
3. Offline simulation proves policy and rollback logic safely on saved data; live production enforcement requires separate operational sign-off, TLS/origin isolation, and real-traffic monitoring.

</details>

- [ ] I ran the online vs. offline + restart verification and confirmed all core verdicts stayed unchanged.
- [ ] I saved my complete case file in `practice/lesson-13/capstone.md`.

---

Previous · [12. Benchmark four WAF configurations](12-benchmark.md)  |  [Course overview](../README.md)
