# 3. Decide when to raise an alert

Moderate · [MyAutoWAF learning project](../README.md)

**Goal** — Turn your two-condition alert rule into a Python detector (`demo.py`), verify it against PostgreSQL with `pytest` (`test_demo.py`), and prove the test catches a broken threshold.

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

## What you need

- Your Stage 1 Python `.venv` and `.env` password file
- PostgreSQL running (`docker compose up -d --wait db`) with `tutorial.sql` loaded
- Save your lab notes in `practice/lesson-03/`

---

## Step 1 · Test the two-condition rule in isolation

Activate your virtual environment from the `MyAutoWAF` root folder and test the compound `and` rule (`total >= 3 * usual and errors / total >= 0.5`) across four error counts:

```bash
source .venv/bin/activate
python - <<'PY'
for errors in [100, 12, 59, 60]:
    usual, total = 20, 120
    flag = total >= 3 * usual and errors / total >= 0.5
    print(f"errors={errors:3d} -> {'REVIEW' if flag else 'QUIET'}")
PY
```

**Expected output:**

```text
errors=100 -> REVIEW
errors= 12 -> QUIET
errors= 59 -> QUIET
errors= 60 -> REVIEW
```

- `12` errors out of `120` (10%) is like a busy sale: volume is high (`6×`), but the error rate is too low to alert.
- `59` errors is just below `50%` (`QUIET`); `60` meets `>= 0.5` (`REVIEW`).

---

## Step 2 · Save `demo.py` to score PostgreSQL data

Create a file named `demo.py` in the `MyAutoWAF` root folder. It fetches the ten-minute buckets from `tutorial.events` in time order, computes the median of `rows[:-1]` (earlier windows only), and evaluates `rows[-1]` (the latest window):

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

---

## Step 3 · Save `test_demo.py` and run both

Create a file named `test_demo.py` in the `MyAutoWAF` root folder:

```python
from demo import report

def test_zone_baselines():
    assert list(report()) == [
        ("docs.test", 120.0, 120, 0, "QUIET"),
        ("shop.test", 20.0, 120, 100, "REVIEW"),
    ]
```

Now make sure PostgreSQL is running, load `POSTGRES_PASSWORD` from `.env`, run `demo.py`, and run `pytest`:

```bash
docker compose up -d --wait db
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < tutorial.sql
source .env
export POSTGRES_PASSWORD
python demo.py
python -m pytest -q test_demo.py
```

**Expected output:**

```text
docs.test 120.0 120 0 QUIET
shop.test 20.0 120 100 REVIEW
.                                                                        [100%]
1 passed in 0.05s
```

---

## Step 4 · Prove the test catches a broken detector

A regression test is only useful if it fails when the rule breaks:

1. In `demo.py`, temporarily change `0.5` to `0.9` and save.
2. Run `python -m pytest -q test_demo.py` — **it should fail** because `100 / 120` (83.3%) is below `90%`, flipping `shop.test` to `QUIET`.
3. Keep `test_demo.py` unchanged, restore `0.5` in `demo.py`, and rerun `python -m pytest -q test_demo.py` — **1 passed**. *(If a rapid edit caches an old result, run `touch demo.py` and retry.)*

---

## Step 5 · Mini-project: save your detector test record

Keep `demo.py` and `test_demo.py`, and create `practice/lesson-03/detection.md` recording:
1. The two site decisions (`docs.test` → `QUIET`, `shop.test` → `REVIEW`).
2. Three boundary test cases for `(baseline, total, errors)`: `(20, 60, 30)`, `(20, 59, 30)`, and `(20, 60, 29)` with their expected decisions.
3. The `pytest` result before and after restoring `0.5`.
4. One benign reason a real site could still trigger `REVIEW` (for example, a broken deployment).

Carry the `shop.test` alert and its `100` error responses into Lesson 4.

---

## Quick self-check (optional)

1. Why would replacing `and` with `or` in `demo.py` cause false alarms?
2. Why would sorting the SQL query newest-first (`ORDER BY bucket DESC`) break `demo.py`?
3. Before dividing `errors / total`, what three edge cases should a production detector guard against?
4. Under a 30-minute (3-window) incident cap, how should four consecutive qualifying 10-minute windows be grouped?
5. Why keep the expected values in `test_demo.py` fixed when deliberately breaking `demo.py`?

<details>
<summary>Answers & explanations</summary>

1. Volume alone would trigger `REVIEW`, so an ordinary promotion with low errors would raise an alert.
2. `rows[-1]` would pick the *oldest* window and `rows[:-1]` would leak future observations into its baseline.
3. Missing/incomplete window (`INCOMPLETE`), complete empty window `total == 0` (`QUIET`), and zero/missing baseline (`NEEDS_BASELINE`).
4. Windows 1–3 form one incident; window 4 starts a new incident.
5. Changing both together would hide the regression the test is meant to catch.

</details>

- [ ] `python demo.py` and `pytest test_demo.py` both pass, and I observed one intentional failure and recovery.
- [ ] I saved my detector notes in `practice/lesson-03/detection.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

When building the full detector after Stage 4, move from single-window alerts to grouped incidents:

1. **Three detection patterns (`anomaly_candidates`):**
   - *Route exploration:* High distinct normalized routes + unusually high 404 share, plus a zone-level 404 / sensitive-route burst check so IP rotation or mid-campaign JA4 pivots cannot evade per-group thresholds.
   - *Single-route burst:* Volume and concentration rising together on one route (comparing errors and latency against that route’s baseline).
   - *Traffic-mix shift:* A network (ASN) or fingerprint (JA4) suddenly claiming a much larger share of requests across synthetic client IDs.
   - *(Optional)* Add a toggleable `threat_indicators` table (known bad JA4s/ASNs) to raise confidence—verify all three patterns still trigger with it disabled.
2. **Incident grouping (`detections`):**
   - Require the same `zone` and `pattern`, strictly consecutive 10-minute windows, and a maximum span of **3 windows (30 minutes)** per incident (a 4th window or any gap starts a new incident).
   - Merge directly when `group_key` is known and matches. If `group_key` changes or is unknown, merge only when both windows share at least **2 anomalous `(method, normalized_route)` pairs** (excluding `/unmatched` placeholders) and the same dominant error class (e.g. `4xx`). Record why each merge happened.

**Pass when:** each labeled pattern creates a candidate, a benign promotion stays below high severity, 3 consecutive qualifying windows merge into 1 incident (even across a group pivot with sufficient overlap), a 4th window starts a new incident, and different zones or gaps never merge.

</details>

---

Previous · [2. Learn what normal looks like](02-baselines.md)  |  [Course overview](../README.md)  |  Next · [4. Replay a proposed rule](04-replay.md)
