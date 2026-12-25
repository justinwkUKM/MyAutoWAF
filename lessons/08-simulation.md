# 8. Simulate a temporary rule

Advanced · optional · [MyAutoWAF learning project](../README.md)

**Goal** — Decide exactly when a temporary rule stops applying. Use a simulated clock and saved events only.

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

## 1. Draw the timeline

**Key idea** — A time limit sets the latest possible end of a rule.

A reviewer approves a rule for the shop at 10:00. It expires at 10:20. Predict the outcome at 10:00, 10:19 and exactly 10:20. What if the reviewer presses stop at 10:10?

**Practice 8.1 · Worked example** — Represent an active period as `[start, end)`. This includes the first instant and excludes the last one. A rule approved at 10:00 for five minutes is already expired at 10:05.

1. **Easy** — Classify 09:59, 10:00 and 10:20 for the twenty-minute rule.
2. **Moderate** — A stop is recorded at 10:10. What should the simulation show at 10:09, 10:10 and 10:15?
3. **Challenge** — Sketch two successive rules, one ending and the next starting at 10:20. Count active rules at 10:19, 10:20 and 10:21 assuming the second expires at 10:30.

**Knowledge check** — Does an expiry time imply that the rule must stay active until then?

<details>
<summary>Hint · 8.1</summary>

Mark each start with a filled circle and each scheduled end with an open circle. Stop can move the effective end earlier.

</details>

<details>
<summary>Solutions and reasoning · 8.1</summary>

1. **Easy** — Inactive, active, inactive.
2. **Moderate** — Active at 10:09, stopped at 10:10 and still stopped at 10:15.
3. **Challenge** — There is exactly one at each instant. The first covers 10:19. Only the second covers 10:20 and 10:21. Their histories retain different rule IDs.

**Knowledge check** — No. A stop or rollback can end it earlier.

</details>

- [ ] I can draw exact start, stop and expiry boundaries.

## 2. Run a simulation

**Key idea** — A function can check the current state without remembering earlier actions.

The numbers below represent minutes after 10:00. The function answers a question about a saved event. It has no network access and makes no changes to a proxy.

```bash
python3 - <<'PY'
def applies(zone, minute, *, complete=True, stopped=False, rollback=False):
    return (zone == "shop.test" and 0 <= minute < 20
            and complete and not stopped and not rollback)

for minute in [0, 19, 20]:
    print(minute, applies("shop.test", minute))
assert not applies("docs.test", 5)
assert not applies("shop.test", 5, complete=False)
assert not applies("shop.test", 10, stopped=True)
assert not applies("shop.test", 12, rollback=True)
PY
```

Expect `0 True`, `19 True` and `20 False`. The assertions check the wrong site, incomplete history, manual stop and rollback. The caller supplies each state in this exercise. The full simulator must remember stops and rollbacks across later windows and restarts.

**Practice 8.2 · Worked example** — Test one condition at a time while holding the rest constant. For example, the shop at minute 5 qualifies. Changing only the zone to docs makes the result false.

1. **Easy** — Add `assert not applies('shop.test', -1)` to the example. Why should it pass?
2. **Moderate** — At minute 5, set each of `complete=False`, `stopped=True` and `rollback=True` separately. Record all results.
3. **Challenge** — Call the function with `stopped=True` at minute 10 and without that flag at minute 11. Explain the surprising result and how to prevent it.

**Knowledge check** — Why use the event time instead of the computer’s current clock in a replay?

<details>
<summary>Hint · 8.2</summary>

Look at the default parameter values. Ask what state is available to the next call.

</details>

<details>
<summary>Solutions and reasoning · 8.2</summary>

1. **Easy** — The interval starts at minute zero. Earlier events must remain unaffected.
2. **Moderate** — All three return false. A single failed condition is enough to disable the simulated match.
3. **Challenge** — The second call returns true because the function forgets the first call. Persist the stop time under the rule ID and derive `stopped` from whether that time has been reached for each event.

**Knowledge check** — The same saved timeline should yield the same results tomorrow.

</details>

- [ ] I can show the difference between a one-call flag and a persistent stop.

## 3. Explain the failure case

**Key idea** — Rollback should be observable and reproducible after a restart.

Suppose the rule starts matching ordinary visitors at minute 12. Record when you noticed, the evidence, who or what retired the rule and how many saved requests would have been affected. Replay the same timeline again. The original events should remain unchanged.

**Practice 8.3 · Worked example** — A rollback ends a simulated decision while preserving its history. A useful record includes the rule, zone, time, reason and the evidence that prompted it.

1. **Easy** — Write a rollback entry for a verified visitor matched at minute 12.
2. **Moderate** — Suppose 3 ordinary and 27 suspicious requests matched before rollback. What fraction of those matches were ordinary?
3. **Challenge** — A process restarts at minute 14. Write three assertions for replaying the stored rule after restart.

**Knowledge check** — Why not delete the rule after rollback?

<details>
<summary>Hint · 8.3</summary>

Keep the original event ID and a stable transition ID. Rebuilding state should not create a new decision.

</details>

<details>
<summary>Solutions and reasoning · 8.3</summary>

1. **Easy** — Example entry — `r1 · shop.test · minute 12 · rollback · verified visitor in event 87 · reviewer Sam`.
2. **Moderate** — 3 of 30, or 10%. This is the share among matches. It says nothing about all ordinary requests that never matched.
3. **Challenge** — The rule remains retired at minute 14. Its earlier decisions are still visible. A second replay produces no duplicate rollback entry for the same event.

**Knowledge check** — Its history explains earlier simulated effects and lets a reviewer reproduce the incident.

</details>

- [ ] I can reconstruct what happened before and after a restart.

## Project assignment · Add temporary rules to the simulator

**Key idea** — The simulator needs both per-rule history and a persistent global stop.

1. Keep alert-only mode as the default. In review mode, let a human activate an approved condition against replayed events.
2. In automatic simulation mode, give each qualifying rule a zone, start time and expiry time. Limit active rules per zone and add a stop switch.
3. Log activation, changes, expiry and rollback. Compare simulated outcomes against the original events and preserve those events unchanged.

**Pass when** advancing the simulated clock retires stale rules, missing or incomplete history prevents activation, a rise in legitimate matches triggers rollback, and the stop switch clears all simulated rules. For an optional end-to-end test, use a separate loopback-only proxy instance with synthetic fixtures to simulate blocks or challenges. Keep the stage 1 observer and production traffic unaffected.

**Practice 8.4 · Worked example** — Use an event log as the simulator’s memory. For rule R, approval at minute 0 followed by rollback at minute 6 means a replay at minute 8 must show R retired.

1. **Easy** — List the minimum fields needed to reconstruct that timeline.
2. **Moderate** — Set the lab limit to one active rule per site. The shop has an active rule. A second qualifies for the shop and a third for docs. Decide each outcome.
3. **Challenge** — Design a restart test for the global stop switch with two active simulated rules and a third awaiting approval.

**Knowledge check** — Can a successful simulation grant production permission?

<details>
<summary>Hint · 8.4</summary>

Track the global switch separately from each rule. Test the state after restart as well as immediately after the action.

</details>

<details>
<summary>Solutions and reasoning · 8.4</summary>

1. **Easy** — Rule ID, zone, event type, event time, expiry, actor or policy, reason and a stable event ID. Preserve the rule version too.
2. **Moderate** — Defer the second shop rule and record the capacity reason. The docs rule may be simulated if it passes its own checks because capacity is scoped per site.
3. **Challenge** — Trigger stop, restart and replay. Both active rules must be retired, pending approval must not activate anything during stop, and resetting the switch must not silently resurrect retired rules.

**Knowledge check** — No. It demonstrates a result on saved events only.

</details>

- [ ] I can verify the rule limit and stop behavior across a restart.

## Graduation exercise

**Key idea** — A useful comparison isolates what changed between two runs.

For a paper run, use the stage 7 example verdicts as the available-model responses and the fallback text as the offline responses. Label your results as predictions until you can repeat the exercise in the built application.

**Final demonstration** — Replay a normal day, a promotion, a sustained anomaly and a case where every rule is too broad. Show the evidence and the decision for each. Then disable the models and repeat the run. The reviewer should still receive a useful report, and no live traffic should change.

**Practice 8.5 · Worked example** — A final demonstration should make mistakes visible. For example, a busy promotion with normal error rates tests whether volume alone can trigger a high-severity alert.

1. **Easy** — Write the expected decisions for a quiet day and a benign promotion under the two-condition detector.
2. **Moderate** — Add a sustained anomaly and a separate incident where all candidate rules affect ordinary users. What should the report distinguish?
3. **Challenge** — Repeat all four cases with models offline and compare the saved results. State which differences are acceptable.

**Knowledge check** — What evidence demonstrates that the exercise stayed offline?

<details>
<summary>Hint · 8.5</summary>

Compare evidence, reviewer text and simulated effects in separate columns.

</details>

<details>
<summary>Solutions and reasoning · 8.5</summary>

1. **Easy** — Both should stay quiet when error rates remain below the threshold. Save the actual counts for each.
2. **Moderate** — The sustained anomaly should be reviewed with its linked windows. The broad-rule incident remains visible with a withholding reason. Recommend a rule only when every replay gate passes.
3. **Challenge** — A template explanation, missing model votes or a manual-review flag are expected. Evidence counts, deterministic replay decisions and original event rows must remain unchanged. Record any change in ranking separately.

**Knowledge check** — Use a replay-only configuration with no enforcement connector, compare original event counts before and after, and inspect the simulation audit log.

</details>

- [ ] I can show four reproducible cases with the models available and unavailable.

## Further study · When to scale PostgreSQL

**Key idea** — A faster query is useful only if the result remains correct and the other work still finishes on time.

First measure ingestion time, the ten-minute aggregation query and seven-day replay. Use `EXPLAIN (ANALYZE, BUFFERS)` on read-only test queries with realistic data volumes. Compare results before and after changing indexes.

If retention or time-range scans become expensive, evaluate [PostgreSQL range partitioning](https://www.postgresql.org/docs/17/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-LIMITATIONS). A time-partitioned primary key must include the partition key. Preserve cross-partition deduplication with a separate event registry keyed by `(zone_id, event_id)` in the same transaction.

Consider TimescaleDB only after measuring a bottleneck. Evaluate a separate analytics store such as ClickHouse only if replay or aggregation still misses the processing deadline. Keep the simpler design whenever it meets the workload.

**Practice 8.6 · Worked example** — Measure the same query over the same data before changing storage. If one run takes 4 seconds and another takes 3, the elapsed time dropped by 25%.

1. **Easy** — A replay drops from 12 seconds to 9. Calculate the percentage reduction.
2. **Moderate** — Compare median run times for 12, 11, 40 seconds before a change and 9, 10, 9 after it. What else must you check?
3. **Challenge** — Write a decision rule for a team whose target is a replay under 15 seconds. A new index saves 2 seconds from a 10-second median but doubles ingestion time beyond its deadline.

**Knowledge check** — Why verify row counts alongside elapsed time?

<details>
<summary>Hint · 8.6</summary>

Measure more than one run and include the workload that pays the cost of maintaining an index.

</details>

<details>
<summary>Solutions and reasoning · 8.6</summary>

1. **Easy** — The saving is 3 seconds out of 12, or 25%.
2. **Moderate** — The medians are 12 and 9 seconds. Check matching results, comparable cache conditions, the slow outlier and the effect on ingestion before accepting the change.
3. **Challenge** — Keep the earlier design for now. Replay already meets its target and the new index breaks ingestion. Record both measurements and investigate the actual bottleneck before partitioning.

**Knowledge check** — A query that accidentally skips part of the history can look faster while producing an unsafe replay result.

</details>

- [ ] I can recommend a storage change only after checking speed and correctness.

## Mini-project · A replayable decision log

Save `practice/simulation.md` with a minute-by-minute timeline of approval, expiry, stop, rollback and restart. Use separate rule IDs for scenarios that would conflict. Include the four-case graduation comparison and record one limitation of the lab.

This log is the final project record. Keep the original exercises and label any results that you predicted rather than measured.

**Completion checklist**

- [ ] Replay the timeline twice, checking that no retired rule returns and that no live request is touched.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [7. Check an AI explanation](07-explanations.md)  |  [Course overview](../README.md)
