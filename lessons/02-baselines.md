# 2. Learn what normal looks like

Easy · [MyAutoWAF learning project](../README.md)

**Goal** — Group saved events into ten-minute UTC windows, compare `shop.test` and `docs.test` against their own past medians, and see why the same traffic count can be normal for one site and unusual for another.

## Before you start · The big picture

120 visits in ten minutes is an ordinary lunch rush at the library (`docs.test`), but a sixfold surge at the corner shop (`shop.test`). To judge what is normal, you check each building’s own past logbook—and if the door counter was unplugged for ten minutes, you record a missing gap instead of writing "zero visits."

**Stateful baselines** group requests into half-open `[start, end)` time windows and use the **median** of complete past windows so a single unusual spike or outage gap cannot distort what "normal" means. Here is how the two sites compare inside MyAutoWAF:

![Site-specific baselines animation](../assets/anim-02-baselines.gif)

```mermaid
flowchart LR
    S["Shop past: 18, 20, 22 (median 20)"] --> SC["Now: 120 -> 6x surge"]
    L["Library past: 115, 120, 125 (median 120)"] --> LC["Now: 120 -> Normal"]
```

## What you need

- Your Stage 1 PostgreSQL database (`compose.yaml` + `tutorial.sql` already loaded)
- Terminal open in the `MyAutoWAF` root folder
- Save your lab notes in `practice/lesson-02/`

---

## Step 1 · Resume PostgreSQL and count the ten-minute windows

Seven days contain `7 × 24 × 6 = 1,008` ten-minute windows. Lesson 1 also loaded one extra observation window on Day 8 (`1,009` total).

Run this query to group all events into ten-minute UTC buckets with PostgreSQL’s `date_bin`:

```bash
docker compose up -d --wait db
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
WITH windows AS (
    SELECT zone,
           date_bin('10 minutes', ts, timestamptz '2026-01-01 00:00+00') AS start_time,
           count(*) AS requests
    FROM tutorial.events
    GROUP BY zone, start_time
)
SELECT zone,
       count(*) AS windows_seen,
       sum(requests) AS total_requests
FROM windows
GROUP BY zone
ORDER BY zone;
SQL
```

**Expected output:**

```text
   zone    | windows_seen | total_requests
-----------+--------------+----------------
 docs.test |         1009 |         121080
 shop.test |         1009 |          20280
(2 rows)
```

Notice `121,080 + 20,280 = 141,360` — every single event from Lesson 1 is accounted for.

---

## Step 2 · Compare the last two windows side by side

Now inspect just the final historical window (`Jan 7, 23:50 UTC`) and the observation window (`Jan 8, 00:00 UTC`):

```bash
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
SELECT zone,
       date_bin('10 minutes', ts, timestamptz '2026-01-01 00:00+00') AS start_time,
       count(*) AS requests,
       count(*) FILTER (WHERE status >= 400) AS errors
FROM tutorial.events
WHERE ts >= timestamptz '2026-01-07 23:50+00'
GROUP BY zone, start_time
ORDER BY zone, start_time;
SQL
```

**Expected output:**

| Site | UTC window start | Requests | Errors |
| --- | --- | ---: | ---: |
| `docs.test` | `2026-01-07 23:50:00+00` | `120` | `0` |
| `docs.test` | `2026-01-08 00:00:00+00` | `120` | `0` |
| `shop.test` | `2026-01-07 23:50:00+00` | `20` | `0` |
| `shop.test` | `2026-01-08 00:00:00+00` | `120` | `100` |

**Why boundaries are half-open `[start, end)`:** A window includes its start timestamp and excludes its end timestamp. An event at `23:59:59` belongs to `23:50`, while `00:00:00` opens the `00:00` window—so no boundary event is ever counted twice.

**Try it:** Add `AND ts < timestamptz '2026-01-08 00:00+00'` to the `WHERE` clause and rerun. Only the two `Jan 7, 23:50` rows remain (`docs.test: 120`, `shop.test: 20`).

---

## Step 3 · Compute a baseline without leaking today’s spike

A **baseline** is your estimate of normal traffic calculated from **earlier complete windows only**:

- For `shop.test`, every earlier window has `20` requests → **median = `20`** (current `120` = **6× surge**).
- For `docs.test`, every earlier window has `120` requests → **median = `120`** (current `120` = **1× normal**).

Two rules to keep baselines honest:
1. **Use the median, not the mean:** In a history of `18, 19, 20, 21, 122`, the mean jumps to `40`, while the median stays `20`.
2. **Never turn an outage gap into zero:** If the importer was offline for ten minutes, mark that window **incomplete** and exclude it from the baseline rather than recording `0` requests.

---

## Step 4 · Mini-project: save your baseline worksheet

Create `practice/lesson-02/baselines.md` with a Markdown table containing:
1. One row for `shop.test` (`2026-01-08 00:00 UTC`, `1008` complete historical samples, median `20`, current `120`, errors `100`, complete = `yes`).
2. One row for `docs.test` (`2026-01-08 00:00 UTC`, `1008` complete historical samples, median `120`, current `120`, errors `0`, complete = `yes`).
3. A third invented row (clearly labeled `hypothetical`) with only `4` complete historical samples out of `7` (insufficient history — held back from detection).

Carry the two complete rows into Lesson 3.

---

## Quick self-check (optional)

1. Which ten-minute bucket do `10:09:59` and `10:10:00` belong to?
2. What is the combined `shop.test` error rate across the last two windows (`20` req / `0` err and `120` req / `100` err)?
3. If history is `10, 20, 30` and the current window has `60` requests, why does accidentally including `60` in the median break a `3×` volume rule?
4. Under a 5-complete-sample policy, does a 7-day history with 2 incomplete windows qualify? What about 3 incomplete windows?
5. What should happen when an import outage creates a missing ten-minute gap?

<details>
<summary>Answers & explanations</summary>

1. `10:09:59` belongs to `10:00`; `10:10:00` opens `10:10` (half-open `[start, end)`).
2. `100 ÷ 140 = 71.43%` (add counts before dividing; averaging `0%` and `83.3%` gives `41.67%`, which over-weights the smaller window).
3. Properly, median = `20` and `3×` cutoff = `60` (passes). Including `60` raises the median to `25` and the cutoff to `75`, hiding the surge.
4. 5 complete samples qualify; 4 do not (mark as insufficient history).
5. Record the gap as incomplete and exclude it from normal baseline samples—never silently count it as `0`.

</details>

- [ ] I ran both window queries in PostgreSQL and verified the totals (`121,080` and `20,280`).
- [ ] I saved my baseline table in `practice/lesson-02/baselines.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

When you build the full application after Stage 4, extend baselines to handle natural variation:

1. **`traffic_windows` table:** Store ten-minute half-open `[start, end)` UTC aggregates per site and route (request count, error fraction, distinct routes per group, latency, and largest group’s share).
2. **`traffic_baselines` table:** Store the **median** and **median absolute deviation (MAD)** for each `(zone, route, time_of_day)` using the same ten-minute slot over the 7 preceding days. Record `sample_count` and the history end timestamp, and always score a new window *before* adding it to history. (Once multi-week history is available in Stage 6, smooth across adjacent slots or split weekday vs. weekend.)
3. **Completeness & zero-variation fallback:** Require at least `5` complete historical samples for a lab score. When `MAD = 0` (identical historical counts), require an explicit minimum absolute change. If delayed events arrive for an earlier slot, recompute that slot and only the later scores that depend on it.

**Pass when:** the same volume looks unusual for `shop.test` and ordinary for `docs.test`, an event at `10:10:00` belongs only to the `10:10` window, and changing tomorrow’s logs cannot change today’s score.

</details>

---

Previous · [1. Read and store web requests](01-events.md)  |  [Course overview](../README.md)  |  Next · [3. Decide when to raise an alert](03-detection.md)
