# 3. Decide when to raise an alert

Moderate · [MyAutoWAF learning project](../README.md)

**Goal** — Turn your pencil-and-paper decision into a detector you can test.

## Before you start · The big picture

A packed shop during a weekend sale is good news, not a break-in. The security guard only calls the manager when *both* the crowd jumps (3× normal) *and* at least half the visits are turned away at the door—and bundles three noisy ten-minute stretches into one incident folder instead of ringing the bell three times.

**Compound detection and incident grouping** pair a volume signal with an error-rate condition to separate benign surges from anomalies, then link consecutive windows into one traceable incident. Here is how the two-condition gate evaluates both cases:

![Compound AND detection animation](../assets/anim-03-detection.gif)

```mermaid
flowchart LR
    W["10-min window"] --> C{"Volume >= 3x AND Errors >= 50%?"}
    C -- "Yes" --> R["REVIEW (group up to 3 windows)"]
    C -- "No" --> Q["QUIET"]
```

## 1. Check the rule in isolation

**Key idea** — A two-condition detector should be tested at both boundaries.

From the MyAutoWAF repository root, run the example below. The detector asks two questions. Did volume reach three times the baseline? Did at least half the requests return errors? Python's `and` requires both answers to be true.

```bash
source .venv/bin/activate
python - <<'PY'
for errors in [100, 12, 59, 60]:
    usual, total = 20, 120
    flag = total >= 3 * usual and errors / total >= 0.5
    print(errors, "REVIEW" if flag else "QUIET")
PY
```

You should see `REVIEW`, `QUIET`, `QUIET`, `REVIEW` in that order. In the variation on the opening challenge, 12 errors out of 120 is 10%. Traffic was high, but the error rate was too low to trigger an alert. Exactly 60 errors meets the threshold.

**Practice 3.1 · Worked example** — At a baseline of 20, the volume cutoff is 60. For exactly 60 requests, the error cutoff is 30. Both comparisons include equality.

1. **Easy** — Predict the decision for 60 requests and 29 errors.
2. **Moderate** — In the loop, use 59 requests and 59 errors with a baseline of 20. Then try 60 requests and 30 errors.
3. **Challenge** — Write a guard for a missing window, a complete empty window and a zero baseline before running the ratio check.

**Knowledge check** — Would replacing `and` with `or` change the result for 120 requests and 12 errors?

<details>
<summary>Hint · 3.1</summary>

Test the smallest value that passes each condition. Guard divisions before calculating them.

</details>

<details>
<summary>Solutions and reasoning · 3.1</summary>

1. **Easy** — QUIET. The volume qualifies, but 29 out of 60 is below 50%.
2. **Moderate** — The first case is QUIET because volume falls short. The second is REVIEW because both cutoffs are met.
3. **Challenge** — One reasonable order is to return INCOMPLETE for missing data, QUIET for a complete empty window and NEEDS_BASELINE for a nonempty window with no positive baseline. Only then evaluate the ratio.

**Knowledge check** — Yes. Volume alone would trigger REVIEW, so a normal promotion could raise an alert.

</details>

- [ ] I can predict outcomes at, just below and just above each threshold.

## 2. Use the database instead of fixed numbers

**Key idea** — Row order determines what the detector treats as history.

Save as `demo.py`. PostgreSQL’s [`date_bin`](https://www.postgresql.org/docs/17/functions-datetime.html#FUNCTIONS-DATETIME-BIN) groups requests by time. Python compares the final window with the median of the earlier windows. The lab flags a site only if volume reaches three times its median and at least half of its requests return errors.

```python
import os
from statistics import median
import psycopg

query = """
SELECT zone, date_bin('10 minutes', ts,
       timestamptz '2026-01-01 00:00+00') AS bucket,
       count(*), count(*) FILTER (WHERE status >= 400)
FROM tutorial.events
GROUP BY zone, bucket ORDER BY zone, bucket
"""

def report():
    groups = {}
    with psycopg.connect(host="127.0.0.1", port=55432,
                         dbname="myautowaf", user="lab",
                         password=os.environ["POSTGRES_PASSWORD"]) as db:
        for zone, ts, total, errors in db.execute(query):
            groups.setdefault(zone, []).append((ts, total, errors))
    for zone, rows in groups.items():
        assert len(rows) == 1009, "Check the tutorial data"
        _, total, errors = rows[-1]
        usual = median(row[1] for row in rows[:-1])
        flag = total >= 3 * usual and errors / total >= 0.5
        yield zone, usual, total, errors, "REVIEW" if flag else "QUIET"

if __name__ == "__main__":
    for row in report():
        print(*row)
```

Trace the shop through the code. The SQL puts the windows in time order. `rows[-1]` selects the latest one. `rows[:-1]` contains only earlier windows. The assertion checks the number of buckets in this particular fixture. In the application you will also check that the right timestamps are present.

**Practice 3.2 · Worked example** — The report stores tuples in time order. Given `(time, 30, 4)`, the value at index 1 is 30 and the value at index 2 is 4.

1. **Easy** — For three rows in time order, which row does `rows[-1]` choose?
2. **Moderate** — Trace counts 10, 20, 30 and 60, with 36 errors in the last row. Calculate the values the detector uses.
3. **Challenge** — Construct a history with the expected number of buckets but the wrong dates. Describe a stronger validation than checking the length.

**Knowledge check** — Why would sorting newest first break this implementation?

<details>
<summary>Hint · 3.2</summary>

An ordered list can still have a gap. Look at which values the assertion actually tests.

</details>

<details>
<summary>Solutions and reasoning · 3.2</summary>

1. **Easy** — The third row, which is the latest because the query sorts by time.
2. **Moderate** — History is 10, 20, 30. Median 20, current count 60, error rate 60%. The decision is REVIEW.
3. **Challenge** — Remove one expected bucket and add one outside the intended range. The length stays the same. Compare the ordered timestamps with the full expected UTC sequence for each site.

**Knowledge check** — The last row would be the oldest, and later observations would leak into its history.

</details>

- [ ] I can trace the SQL ordering through the Python slices.

## 3. Turn your prediction into a test

**Key idea** — A regression test protects a behavior while the implementation changes.

Save as `test_demo.py`. This test checks both the alert and the quiet site.

```python
from demo import report

def test_zone_baselines():
    assert list(report()) == [
        ("docs.test", 120.0, 120, 0, "QUIET"),
        ("shop.test", 20.0, 120, 100, "REVIEW"),
    ]
```

Only source the local `.env` file you created. If you stopped PostgreSQL after stage 2, run `docker compose up -d --wait db` first. Repeat the import to check that counts stay fixed.

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < tutorial.sql
source .env
export POSTGRES_PASSWORD
python demo.py
python -m pytest -q test_demo.py
```

**Expected output** — The columns show site, historical median, current requests, errors and decision.

```text
docs.test 120.0 120 0 QUIET
shop.test 20.0 120 100 REVIEW
```

If you already loaded `tutorial.sql` in stage 1, this run will show `INSERT 0 0` right away (on a fresh database, the first import inserts 141,360 rows and a repeat run shows `INSERT 0 0`) followed by one passing test. The primary key prevents double counting. The docs site stays quiet because its volume is normal and it has no errors.

**Try it.** As a worked example, changing the error threshold in `demo.py` to `0.9` makes the existing shop test fail. Run the test and read the difference between expected and actual results. The shop now falls below 90%. Restore `0.5`, save and rerun the test. If a rapid edit leaves an old result, run `touch demo.py` before retrying. Keep the expected results fixed during this exercise.

**Practice 3.3 · Worked example** — A useful test fails when its rule is broken. For example, a test at exactly 50% can catch an accidental change from `>=` to `>`.

1. **Easy** — Run the unchanged test. Record the expected decision for each zone.
2. **Moderate** — Calculate a threshold that would flip the shop to QUIET while leaving docs unchanged. Verify it, then restore the file.
3. **Challenge** — Write three boundary cases for a helper taking baseline, total and errors. Each case should isolate one decision.

**Knowledge check** — Why keep the expected result fixed when deliberately breaking the detector?

<details>
<summary>Hint · 3.3</summary>

Keep two values fixed and change one by the smallest meaningful amount.

</details>

<details>
<summary>Solutions and reasoning · 3.3</summary>

1. **Easy** — The docs site is QUIET and the shop is REVIEW. One test should pass.
2. **Moderate** — Any error cutoff above 100 ÷ 120 works, for example 0.85. The expected shop result will fail until 0.5 is restored.
3. **Challenge** — For `(20,60,30)` expect REVIEW. For `(20,59,30)` expect QUIET on volume. For `(20,60,29)` expect QUIET on error rate. Run all three after extracting the helper.

**Knowledge check** — Changing both together would hide the regression the test is supposed to expose.

</details>

- [ ] I can show a test failing for the intended reason and passing after restoration.

## Project assignment · Connect observations into incidents

**Key idea** — Grouping reduces repeated alerts while retaining the evidence behind each one.

Practice grouping the windows on paper now. Implement the detector once the stage 2 baseline tables are ready.

A **candidate** is a window worth checking. An **incident** collects related candidates so a reviewer can follow what happened over time. Before coding, sketch four adjacent windows for the same site and group. Apply the rules below and mark where the second incident starts.

1. Flag unusual route exploration when a group touches many distinct routes and receives an unusually high share of missing-page responses. Count normalized routes and retain a separate count of distinct redacted resource IDs where needed. Also include a zone-level 404 and sensitive-route burst check so rotating IPs and mid-campaign TLS fingerprint pivots do not evade per-group thresholds.
2. Flag repeated activity on one route when request volume and concentration rise together. Compare errors and response time with the usual values for that route.
3. Flag a shift in traffic mix when a network or fingerprint suddenly accounts for a much larger share of requests. Group across synthetic client IDs and require supporting evidence before raising severity.
4. *(Optional threat intelligence)* Add a toggleable `threat_indicators` table (known malicious JA4 fingerprints, ASNs and campaign tags) to raise candidate confidence and link activity to known campaigns. Verify that all three patterns still trigger with threat intelligence disabled.

Save the observed values, baseline and reason in `anomaly_candidates`. Keep one row per incident in `detections` and link each contributing window. Use these initial lab settings to decide which candidates belong together.

- Require the same zone and pattern. Compare consecutive ten-minute windows only. Start a new incident after a gap or once the incident spans three windows (30 minutes), even if the activity continues.
- Within those limits, merge matching groups only when the group key is known. If the group changes or is unknown, require at least two shared anomalous method and normalized route pairs plus the same dominant error class, such as 4xx. Exclude unmatched-path placeholders from the overlap count.
- Keep candidates separate when evidence is insufficient. Record which criteria justified each merge. A shared fingerprint alone cannot establish identity or prove AI involvement.

**Pass when** each labeled pattern produces a candidate and a promotion with ordinary visitor diversity stays below high severity. Three consecutive qualifying windows should form one incident, including a group change with sufficient overlap. A fourth window starts a new incident. Verify that a different zone, a missing window or a changed group sharing only one popular route keeps incidents separate. If you add the optional `threat_indicators` table, verify that toggling it off leaves baseline candidate detection intact.

**Practice 3.4 · Worked example** — Think of an incident as a short timeline. Qualifying windows at 10:00 and 10:10 can join. A gap before 10:30 starts a separate timeline.

1. **Easy** — Group four consecutive qualifying windows for the same site, pattern and known group using the 30-minute limit.
2. **Moderate** — Two adjacent candidates share the same zone and pattern but have different groups. They share one popular route and the same error class. Merge or separate?
3. **Challenge** — Create a positive merge case and a negative case that differs only by zone.

**Knowledge check** — Why retain links to contributing windows after grouping?

<details>
<summary>Hint · 3.4</summary>

Check the site and time limits before comparing overlap. A missing group is not evidence of a shared identity.

</details>

<details>
<summary>Solutions and reasoning · 3.4</summary>

1. **Easy** — The first three form one incident. The fourth begins another.
2. **Moderate** — Keep them separate. The changed-group rule needs at least two shared anomalous method and route pairs as well as the same dominant error class.
3. **Challenge** — Use adjacent windows of one pattern with changed groups, matching 4xx dominance and two shared unusual pairs such as GET on products and GET on search. Merge within the shop. Change the second site to docs and keep them separate.

**Knowledge check** — Reviewers can reconstruct the decision and see whether a merge was justified.

</details>

- [ ] I can justify an incident merge and a split using the stored evidence.

## Mini-project · A detector test record

Keep `demo.py` and `test_demo.py`. In `practice/detection.md`, record the two site decisions, the three boundary cases and the test result before and after restoring the threshold. Explain one benign reason for an alert.

Carry the shop alert and its 100 error responses into lesson 4.

**Completion checklist**

- [ ] Demonstrate one intentional failure, restore the original detector and show a passing test.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [2. Learn what normal looks like](02-baselines.md)  |  [Course overview](../README.md)  |  Next · [4. Replay a proposed rule](04-replay.md)
