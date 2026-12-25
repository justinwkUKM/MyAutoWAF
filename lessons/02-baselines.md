# 2. Learn what normal looks like

Easy · [MyAutoWAF learning project](../README.md)

**Goal** — Explain why the same number of requests can be ordinary for one site and unusual for another.

## Before you start · The big picture

120 visits in ten minutes is an ordinary lunch rush at the library (`docs.test`), but a sixfold surge at the corner shop (`shop.test`). To judge what is normal, you check each building’s own past logbook—and if the door counter was unplugged for ten minutes, you record a missing gap instead of writing "zero visits."

**Stateful baselines** group requests into half-open `[start, end)` time windows and use the **median** of complete past windows so a single unusual spike or outage gap cannot distort what "normal" means. Here is how the two sites compare inside MyAutoWAF:

![Site-specific baselines animation](../assets/anim-02-baselines.gif)

```mermaid
flowchart LR
    S["Shop past: 18, 20, 22 (median 20)"] --> SC["Now: 120 -> 6x surge"]
    L["Library past: 115, 120, 125 (median 120)"] --> LC["Now: 120 -> Normal"]
```

## 1. Count the windows

**Key idea** — A time bucket groups many requests into one observation.

Start in the project folder. Resume the stage 1 database if you stopped it. Seven days contain 7 × 24 × 6 = 1,008 ten-minute windows. We saved one more window to test our prediction. Keep it out of the history.

```bash
docker compose up -d --wait db
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
WITH windows AS (
    SELECT zone, date_bin('10 minutes', ts,
           timestamptz '2026-01-01 00:00+00') AS start_time,
           count(*) AS requests
    FROM tutorial.events
    GROUP BY zone, start_time
)
SELECT zone, count(*) AS windows_seen,
       sum(requests) AS total_requests
FROM windows GROUP BY zone ORDER BY zone;
SQL
```

The inner query collects events into time buckets. The outer query counts the buckets and adds their requests. Expect 1,009 windows for both sites, with 121,080 requests for docs and 20,280 for the shop. Add those totals to check stage 1.

**Practice 2.1 · Worked example** — An hour contains six ten-minute windows. A site with two requests in each contributes 12 requests, while its window count is still six.

1. **Easy** — How many ten-minute windows fit in 48 hours?
2. **Moderate** — Use the first query to calculate the difference in total requests between docs and shop.
3. **Challenge** — Change the interval in the first query to `20 minutes`. Predict and verify the new number of occupied buckets per site and the totals.

**Knowledge check** — Should a partial bucket be compared with a complete bucket as if they had equal exposure?

<details>
<summary>Hint · 2.1</summary>

Pair adjacent ten-minute buckets, then decide what to do with the one left over.

</details>

<details>
<summary>Solutions and reasoning · 2.1</summary>

1. **Easy** — 48 × 6 = 288 windows.
2. **Moderate** — 121,080 − 20,280 = 100,800. Each earlier window contributes a difference of 100.
3. **Challenge** — There are 504 historical buckets plus one final bucket, so 505 per site. Totals remain 121,080 and 20,280. The last bucket covers only ten minutes of data.

**Knowledge check** — No. Wait for completion or explicitly adjust for observed time.

</details>

- [ ] I can change the bucket size and reconcile the total number of events.

## 2. Compare just the last two windows

**Key idea** — Time boundaries and denominators determine whether counts can be compared.

```bash
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
SELECT zone, date_bin('10 minutes', ts,
       timestamptz '2026-01-01 00:00+00') AS start_time,
       count(*) AS requests,
       count(*) FILTER (WHERE status >= 400) AS errors
FROM tutorial.events
WHERE ts >= timestamptz '2026-01-07 23:50+00'
GROUP BY zone, start_time ORDER BY zone, start_time;
SQL
```

| Site | UTC window start | Requests | Errors |
| --- | --- | ---: | ---: |
| Docs | Jan 7, 23:50 | 120 | 0 |
| Docs | Jan 8, 00:00 | 120 | 0 |
| Shop | Jan 7, 23:50 | 20 | 0 |
| Shop | Jan 8, 00:00 | 120 | 100 |

**Try it.** Move the lower limit to midnight on January 8. Which two rows disappear? A window includes its start and excludes its end. An event at exactly midnight belongs to January 8.

**Practice 2.2 · Worked example** — Treat the start as included and the end as excluded. The event at 23:59:59 is in the 23:50 window, while midnight opens a new window.

1. **Easy** — Place 10:09:59 and 10:10:00 in ten-minute buckets.
2. **Moderate** — Calculate the combined shop error rate over the last two windows. Compare it with the simple average of the two percentages.
3. **Challenge** — Modify the second query to select only the last complete window of January 7. Preserve both sites.

**Knowledge check** — Why avoid inclusive end times on adjacent intervals?

<details>
<summary>Hint · 2.2</summary>

Add counts before dividing. For a single bucket, use a lower bound and an exclusive upper bound.

</details>

<details>
<summary>Solutions and reasoning · 2.2</summary>

1. **Easy** — The first belongs to 10:00 and the second to 10:10.
2. **Moderate** — 100 ÷ 140 = 71.43%. The simple average is about 41.67% and gives the smaller window too much weight.
3. **Challenge** — Keep the existing lower bound and add `AND ts < timestamptz '2026-01-08 00:00+00'` before GROUP BY. Docs has 120 requests, shop has 20 and both have zero errors.

**Knowledge check** — An event exactly on the shared boundary could be counted twice.

</details>

- [ ] I can assign boundary events once and calculate a weighted error rate.

## 3. Choose a baseline

**Key idea** — An earlier history gives you a reference that today’s observation cannot change.

A **baseline** is your estimate of normal activity. In this generated week every earlier shop window has 20 requests. The median is 20 even though the latest count is 120. The docs median is 120. In the next stage Python will calculate both for you.

**Check yourself.** If an importer stops for ten minutes, should you record zero traffic? No. A missing observation tells you nothing about the actual count. Keep it separate from a complete window with zero events.

**Practice 2.3 · Worked example** — For an odd number of sorted counts, choose the middle one. With an even number, average the middle two. For 8, 10, 12 and 14 the median is 11.

1. **Easy** — Find the median of 21, 18 and 20.
2. **Moderate** — Compare the median and arithmetic mean of 18, 19, 20, 21 and 122.
3. **Challenge** — The history is 10, 20, 30. A current window has 60 requests. Check a threefold volume rule with and without incorrectly including the current count.

**Knowledge check** — What should happen when a known import outage creates a gap?

<details>
<summary>Hint · 2.3</summary>

Sort first. Compare the same current value with both cutoffs.

</details>

<details>
<summary>Solutions and reasoning · 2.3</summary>

1. **Easy** — Sort to 18, 20, 21. The median is 20.
2. **Moderate** — The median is 20. The sum is 200, so the mean is 40. One large value shifts the mean substantially.
3. **Challenge** — The proper median is 20 and the cutoff is 60, so the volume check passes. Including 60 raises the median to 25 and the cutoff to 75, hiding the increase.

**Knowledge check** — Record the gap and exclude it from normal samples. Do not silently count it as zero.

</details>

- [ ] I can compute a median using earlier complete observations only.

## Project assignment · Let normal traffic vary

**Key idea** — A baseline needs a measure of variation and a record of how much data supports it.

Practice the calculations now. Build the tables after the stage 1 importer works.

Try a history of 18, 19, 20, 21 and 22. The median is 20. The distances from 20 are 2, 1, 0, 1 and 2. Their median is 1. This is the **median absolute deviation**, a measure of typical variation. Calculate it for five identical values to see why a zero-variation fallback matters.

1. Write ten-minute UTC aggregates to `traffic_windows`. Include the start and exclude the end. Track site and route totals separately from group statistics. Calculate error fraction, distinct routes per group, latency and the largest group’s share of requests.
2. Store the median and median absolute deviation in `traffic_baselines` for each site, route and time of day. Start with the same ten-minute slot on the seven preceding days. Record the number of samples and the end of the history used. Compute the score before adding the new observation. When weekday and weekend traffic differ sharply, plan to smooth across adjacent ten-minute slots or split baselines by day type (weekday vs. weekend) once multi-week history is available in stage 6.
3. Require at least five complete historical samples for a lab score. Track import completeness so that a missing interval differs from a genuine zero count. If historical variation is zero, require an explicit minimum change. Recompute affected windows when delayed events arrive.

**Pass when** the same volume looks unusual for the shop and ordinary for the docs site, an event at 10:10 belongs only to the next window, and changing tomorrow’s logs cannot change today’s score.

**Practice 2.4 · Worked example** — Test the baseline with a tiny history first. For 10, 10 and 13 the median is 10 and the absolute deviations are 0, 0 and 3, with median 0.

1. **Easy** — Compute the median and median absolute deviation for five counts of 20.
2. **Moderate** — Two of seven historical slots are incomplete. Is there enough data under the five-sample policy? Repeat with three incomplete slots.
3. **Challenge** — Design a regression test for late data. A complete slot at 10:00 gains two late events. Which results should be reconsidered?

**Knowledge check** — Why keep a separate baseline for each route and site?

<details>
<summary>Hint · 2.4</summary>

Write the timestamps used to calculate each score. Only scores depending on changed inputs need recomputation.

</details>

<details>
<summary>Solutions and reasoning · 2.4</summary>

1. **Easy** — They are 20 and 0. The score needs a minimum-change rule when variation is zero.
2. **Moderate** — Five complete observations qualify. Four do not. Save the sample count and mark the latter result as insufficient history.
3. **Challenge** — Recompute that slot and later results whose history uses it. Earlier windows stay unchanged. Repeating the same correction must not add the events twice.

**Knowledge check** — Traffic that is ordinary on one route may be unusual elsewhere.

</details>

- [ ] I can report the sample count, normal value and variation with each baseline.

## Mini-project · A baseline worksheet

Save `practice/baselines.md` with one row per site. Include the window start, historical sample count, median, current count, errors and completeness. Add a third example with insufficient history. Label any invented example clearly.

Use the two complete rows as inputs to the detector in lesson 3. The incomplete row should be held back.

**Completion checklist**

- [ ] Recalculate each median by hand and show why the current window is excluded.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [1. Read and store web requests](01-events.md)  |  [Course overview](../README.md)  |  Next · [3. Decide when to raise an alert](03-detection.md)
