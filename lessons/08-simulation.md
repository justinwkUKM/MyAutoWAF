# 8. Simulate a temporary rule

Advanced · optional · [MyAutoWAF learning project](../README.md)

**Goal** — Simulate a temporary rule strictly offline over a half-open `[start, end)` interval, verify early rollback and persistent global stop across restarts, and complete the four-case graduation check.

## Before you start · The big picture

Before ever installing an automatic door gate, the shop runs a dry-run on recorded footage with a 20-minute timer, a cap of one active gate per building, an automatic rollback if a regular customer is stopped, and a red master switch that stays off even if the power blinks.

**Offline rule simulation** tracks each temporary rule over half-open `[start, end)` intervals in a persistent event log so expiry, rollback, per-site caps, and global stop switches behave identically across restarts without touching live traffic. Here is how rollback and restart persistence work on the timeline:

![Offline rule timeline, rollback and restart animation](../assets/anim-08-simulation.gif)

```mermaid
flowchart LR
    A["Approved rule [start, expiry)"] --> S["Offline clock replay"]
    S --> E{"Expiry, rollback, or global stop?"}
    E -- "No" --> ACT["Simulated match (offline only)"]
    E -- "Yes" --> RET["Retired (persisted across restarts)"]
```

## What you need

- Python 3 (standard library only — completely offline, no live proxy)
- Save your lab notes in `practice/lesson-08/`

---

## Step 1 · Trace the `[10:00, 10:20)` timeline

A reviewer approves simulated rule `r1` for `shop.test` at `10:00` with a 20-minute limit (`[10:00, 10:20)`):
- `09:59` → **inactive** (before start)
- `10:00` → **active** (start included)
- `10:19` → **active**
- `10:20` → **inactive** (end excluded — so a back-to-back rule starting at `10:20` never overlaps)

If a rollback or stop occurs at `10:12`, the rule is retired at `10:12` and stays retired at `10:14`, `10:15`, and beyond — **even after a restart**.

---

## Step 2 · Run the stateless check and spot its flaw

Run this offline Python snippet (minutes after `10:00`):

```bash
python3 - <<'PY'
def applies(zone, minute, *, complete=True, stopped=False, rollback=False):
    return (
        zone == "shop.test"
        and 0 <= minute < 20
        and complete
        and not stopped
        and not rollback
    )

for minute in [-1, 0, 19, 20]:
    print(f"minute={minute:2d} -> {applies('shop.test', minute)}")

assert not applies("docs.test", 5)
assert not applies("shop.test", 5, complete=False)
assert not applies("shop.test", 10, stopped=True)
assert not applies("shop.test", 12, rollback=True)
print("All boundary checks passed.")
PY
```

**Expected output:** `-1 -> False`, `0 -> True`, `19 -> True`, `20 -> False`, followed by `All boundary checks passed.`

**Spot the flaw:** Calling `applies("shop.test", 10, stopped=True)` followed by `applies("shop.test", 11)` returns `True` at minute 11 because this function has **no memory**. A real simulator must persist `retired_at_minute` and `global_stopped_at` in an event log so stops and rollbacks survive later windows and process restarts.

---

## Step 3 · Trace rollback, restart, and the four-case graduation check

Walk through two final checks on paper:

1. **Rollback & restart:** At minute `12`, `r1` matches a regular visit and rolls back (`r1 · shop.test · 10:12 · rollback · benign match`). At minute `14`, the process restarts and replays the log. Three assertions must hold:
   - `r1` remains retired at minute `14` (and never resurrects if the global stop switch is later reset).
   - Earlier simulated decisions from `10:00–10:11` stay visible in the audit log (never delete retired rules).
   - Replaying the same log twice creates zero duplicate rollback entries.
2. **Graduation comparison (models on vs. models offline):** Compare four cases — **normal day**, **benign promotion**, **sustained anomaly**, and **broad-rule incident (all rules fail replay)** — first with AI review enabled, then with models offline. Only the explanation text / manual-review flag may change; evidence counts, replay decisions, and original event rows must stay **identical**. Any failed replay gate or active global stop prevents simulation even if both AI reviewers voted `alert`, and you must be able to reconstruct every decision from the audit record with AI turned off.

---

## Step 4 · Mini-project: save your replayable decision log

Create `practice/lesson-08/simulation.md` containing:
1. A minute-by-minute timeline of approval (`10:00`), active period, rollback (`10:12`), restart (`10:14`), and expiry (`10:20`).
2. A per-site cap check (`max 1 active rule per site`: shop already has 1 active rule → defer second shop rule, allow a qualifying docs rule).
3. Your four-case graduation comparison table (models available vs. models offline) and one limitation of this offline lab.

---

## Quick self-check (optional)

1. Why use the event timestamp instead of the computer’s wall clock in a replay simulator?
2. Why keep a retired rule in the database instead of deleting it after rollback?
3. If the global stop switch is triggered while two rules are active and a third is pending, what must happen after a restart and after clearing the switch?
4. Can a successful offline simulation grant permission to enforce rules on live production traffic?
5. When benchmarking PostgreSQL storage changes (indexes or partitioning), why must you check row counts alongside elapsed query time?

<details>
<summary>Answers & explanations</summary>

1. So replaying the exact same saved timeline tomorrow produces the exact same decisions.
2. Its history explains earlier simulated effects and allows full incident reconstruction.
3. Both active rules stay retired across the restart, the pending rule cannot activate while stopped, and clearing the switch allows *new* rules without ever resurrecting previously retired ones.
4. **No.** Simulation only demonstrates behavior on saved events.
5. A query that accidentally skips part of the history can look faster while producing an unsafe replay result.

</details>

- [ ] I ran the offline boundary checks and explained why persistent event-log state is needed across restarts.
- [ ] I saved my simulation log and graduation comparison in `practice/lesson-08/simulation.md`.

---

<details>
<summary>Second-pass build spec & PostgreSQL scaling notes (optional)</summary>

### Offline simulator build
1. Keep alert-only mode as the default. Pass the policy decision to the simulator. Only an approval for the exact zone, incident, evidence version, rule conditions and replay counts can activate a rule. Use the rule identity from that decision.
2. In automatic simulation mode, assign each qualifying rule a `zone`, `start_time`, and `expiry_time`, enforce a per-zone active cap, and add a persistent global stop switch.
3. Log activation, changes, expiry, and rollback in PostgreSQL without ever modifying the original `http_logs` rows.

**Pass when:** advancing the simulated clock retires stale rules, incomplete history prevents activation, rising legitimate matches trigger rollback, and the global stop switch retires all active rules and persists across restarts.

### When to scale PostgreSQL
- Measure ingestion time, 10-minute aggregation, and 7-day replay first with `EXPLAIN (ANALYZE, BUFFERS)` on realistic volumes before changing storage.
- If retention or range scans become a bottleneck, evaluate [PostgreSQL range partitioning](https://www.postgresql.org/docs/17/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-LIMITATIONS) (preserving cross-partition `(zone_id, event_id)` deduplication via an event registry in the same transaction).
- Consider TimescaleDB or ClickHouse only after measured bottlenecks miss processing deadlines; keep the simpler design whenever it meets both speed and correctness targets.

</details>

---

Previous · [7. Check an AI explanation](07-explanations.md)  |  [Course overview](../README.md)  |  Next · [9A. Local deployment](09-deployment.md)  |  Advanced local track · [10. Connect incidents across time](10-incident-links.md)
