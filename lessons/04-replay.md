# 4. Replay a proposed rule

Moderate · [MyAutoWAF learning project](../README.md)

**Goal** — Replay two candidate rules against seven days of saved traffic in PostgreSQL, see why equal `100%` coverage can hide huge collateral damage, and apply an exact `≤ 0.01%` safety gate before rounding.

## Before you start · The big picture

Before proposing a restriction, the guard checks how much of today’s suspicious activity it would match. Then the guard checks last week’s records to see how many earlier requests it would have matched.

**Rule replay** measures coverage and known ordinary matches in the current incident. It separately measures historical matches across seven complete days, including verified bots, before recommending a rule to a human. Here is how MyAutoWAF compares a broad rule against a narrow one:

![7-day historical rule replay animation](../assets/anim-04-replay.gif)

```mermaid
flowchart LR
    R["Candidate rule"] --> C["Current incident: coverage and ordinary matches"]
    R --> H["Seven-day history: matches, bots and completeness"]
    C --> G{"All safety checks pass?"}
    H --> G
    G -- "Yes" --> REC["Recommend for human review"]
    G -- "No" --> W["Withhold rule (keep alert)"]
```

## What you need

- PostgreSQL running (`docker compose up -d --wait db`) with `tutorial.sql` loaded
- Save your lab notes in `practice/lesson-04/`

---

## Step 1 · Predict the trade-off before running SQL

In Lesson 3, `shop.test` had `120` recent requests (`100` suspicious `404`s labeled `group-x`, and `20` ordinary `200`s) after `1,008` earlier windows of `20` requests each (`20,160` historical requests).

Before running the replay query, write down your prediction for two candidate rules:
1. **`whole-site`** (matches every request to `shop.test`) — How many ordinary requests will it hit *now*? How many of the `20,160` *prior* requests will it hit?
2. **`group-x`** (matches only the suspicious cohort) — How many ordinary requests *now* and *prior* will it hit?

---

## Step 2 · Save `replay.sql` and run the replay

Create a file named `replay.sql` in the `MyAutoWAF` root folder:

```sql
WITH sample AS (
    SELECT ts >= timestamptz '2026-01-08 00:00+00' AS recent,
           cohort = 'group-x' AS suspect
    FROM tutorial.events
    WHERE zone = 'shop.test'
      AND ts >= timestamptz '2026-01-01 00:00+00'
      AND ts <  timestamptz '2026-01-08 00:10+00'
), candidates AS (
    SELECT rule, recent, suspect,
           (rule = 'whole-site' OR suspect) AS hit
    FROM sample CROSS JOIN (VALUES ('group-x'), ('whole-site')) AS r(rule)
)
SELECT rule,
       count(*) FILTER (WHERE recent AND suspect AND hit) AS covered,
       count(*) FILTER (WHERE recent AND NOT suspect AND hit) AS other_now,
       count(*) FILTER (WHERE NOT recent AND hit) AS prior_hits,
       count(*) FILTER (WHERE NOT recent) AS prior_total
FROM candidates
GROUP BY rule
ORDER BY rule;
```

Run it against PostgreSQL:

```bash
docker compose up -d --wait db
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < replay.sql
```

**Expected output:**

```text
    rule    | covered | other_now | prior_hits | prior_total
------------+---------+-----------+------------+-------------
 group-x    |     100 |         0 |          0 |       20160
 whole-site |     100 |        20 |      20160 |       20160
(2 rows)
```

**Decision:** Both rules cover `100 / 100` (`100%`) of suspicious requests, but `whole-site` also hits `20` ordinary requests now and all `20,160` historical requests. **Recommend `group-x` for human review and withhold `whole-site`.**

> **Why this toy example is easy:** Here `group-x` defines both the label and the rule. In a real system (and in `scripts/generate_traffic.py`), grading labels must stay separate from observed attributes (`method`, `route`, `asn`, `ja4`).

---

## Step 3 · Check the `≤ 0.01%` cutoff and prove seven-day coverage

Our lab safety gate requires **both** exact historical impact (`≤ 0.01%`, or `prior_hits × 10000 <= prior_total`) **and** a proven seven-day coverage record for the zone and replay interval. Never assume history is complete by default:

- Distinguish a **known empty window** (collector was healthy, zero traffic arrived) from **missing data** (an outage or gap).
- Use the seven full UTC days ending at midnight on the incident date. Check all **1,008 ten-minute receipts** against the actual event counts for that zone, with traffic on each day. A six-day interval from noon to noon touches seven calendar dates and still fails. Reject duplicate event IDs, wrong-zone rows and timestamps outside the interval.

Run this quick Python check to see both rules in action:

```bash
python3 - <<'PY'
# 1. Exact integer 0.01% check before display rounding
for hits, total in [(1, 20160), (2, 20160), (3, 20160), (1, 9999)]:
    pct = 100 * hits / total
    ok = total > 0 and hits * 10000 <= total
    print(f"impact {hits}/{total:5d} (display {pct:.2f}%) -> {'PASS' if ok else 'WITHHOLD'}")

# 2. Coverage check: only 7 complete days with traffic and 0 missing windows qualify
cases = [
    ("7 complete days", dict(hours=168, days_with_traffic=7, missing_windows=0, known=True)),
    ("6 days only",     dict(hours=144, days_with_traffic=6, missing_windows=0, known=True)),
    ("noon to noon",    dict(hours=144, days_with_traffic=7, missing_windows=0, known=True)),
    ("missing gap",     dict(hours=168, days_with_traffic=7, missing_windows=1, known=True)),
    ("unknown coverage",dict(hours=168, days_with_traffic=7, missing_windows=0, known=False)),
]
for label, c in cases:
    ok = c["known"] and c["hours"] == 168 and c["missing_windows"] == 0 and c["days_with_traffic"] == 7
    print(f"coverage {label:16s} -> {'QUALIFIES' if ok else 'WITHHOLD (keep alert open)'}")
PY
```

**Expected output:**
- Only `1/20160` and `2/20160` pass the `0.01%` gate (`1/9999` is withheld even though it rounds to `0.01%`).
- Only **`7 complete days`** qualifies; 6 days, a missing gap, and unknown coverage all withhold the rule while keeping the incident open.

---

## Step 4 · Mini-project: save your rule review report

Keep `replay.sql` and create `practice/lesson-04/replay.md` with a table containing:
1. The measured row for `group-x` (`100/100` coverage, `0` ordinary now, `0/20160` prior → `RECOMMEND`).
2. The measured row for `whole-site` (`100/100` coverage, `20` ordinary now, `20160/20160` prior → `WITHHOLD` — too broad).
3. A third hypothetical row (`incomplete-history`) with `0` prior matches across only `6` complete days → `WITHHOLD` (`INCOMPLETE_HISTORY`), keeping the incident open.

Carry the two measured rows into Lesson 5.

**Pausing the lab:** Run `docker compose stop db` when done; resume with `docker compose up -d --wait db`.

---

## Quick self-check (optional)

1. Why does `100%` coverage alone never prove a rule is safe?
2. If you add a negative-control rule `'none'` to `replay.sql`, why is its `prior_total` still `20,160`?
3. What should `0` historical matches in an *empty* history mean?
4. If a rule has `99%` coverage and `0.0004%` historical matches, but matches `1` verified bot, should it be recommended?
5. If every candidate rule fails replay, should the incident disappear?

<details>
<summary>Answers & explanations</summary>

1. Coverage only counts suspicious requests; it says nothing about ordinary requests affected now or in the past.
2. Every candidate is evaluated against the exact same historical population, even a rule that matches nothing.
3. Insufficient evidence (`INCOMPLETE_HISTORY`) — withhold the rule and keep the alert.
4. **No.** Every safety gate must pass; high coverage never overrides a verified-bot match.
5. **No.** The incident records unusual traffic; recommending a rule is a separate decision.

</details>

- [ ] I ran `replay.sql` and verified why `group-x` passes while `whole-site` is withheld.
- [ ] I saved my rule review table in `practice/lesson-04/replay.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

For the full application build, return to [Lesson 1](01-events.md) and implement Stages 1–4 in order. *(To test multi-attribute replay against realistic `events.jsonl` and separate `labels.jsonl` right away, run [`scripts/generate_traffic.py`](../scripts/generate_traffic.py).)*

1. **`recommended_rules` table:** Scope each rule to one zone using allowlisted fields only (`method`, `route`, `asn`, `ja4`, `browser_family` — exclude individual IP addresses). Evaluate current and historical requests with the exact same matcher.
2. **`rule_validations` table:** Store raw numerators, denominators, and percentages for coverage, current known-benign matches, 7-day historical matches, and verified-bot matches.
3. **All five safety gates:** Require `≥ 80%` coverage, `≤ 0.01%` historical matches (exact integer check), `0` current benign matches, `0` verified-bot matches, and `7` complete nonempty days of history. Never silently broaden a rule if a field (such as `ja4`) is missing—create a distinct candidate and replay it independently.
4. **Larger acceptance fixture (`1,000,000` prior requests, `2,000` suspicious + `200` ordinary now):**
   - *Recommend:* `(route, method, ja4, asn)` matches `1,800/2,000` (`90%`), `4/1,000,000` (`0.0004%`), `0` bots, `0` ordinary now.
   - *Withhold:* Remove `ja4` → best remaining rule hits `2,000/1,000,000` (`0.2%`) → keep incident open with a *"too broad"* warning.
5. **CLI deliverable:** A deterministic replay command accepting a zone and time range that prints observed change, evidence, decision, replay counts, and any withholding reason.

</details>

---

Previous · [3. Decide when to raise an alert](03-detection.md)  |  [Course overview](../README.md)  |  Next · [5. Review an incident](05-review.md)
