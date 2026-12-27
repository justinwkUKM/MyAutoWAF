# 12. Benchmark four WAF configurations

Advanced · optional local track · [MyAutoWAF learning project](../README.md)

**Goal** — Pick a configuration on one week of traffic, then measure how it performs on a different week. Lesson 6 gave you two ready-made queues. Here each configuration must find its own incidents, and missed incidents stay in the denominator.

![Four configurations share one review budget. Selection freezes before the test week.](../assets/anim-12-benchmark.svg)

## What you need

- Python 3.12+ and Git (no Docker, database, or live model required)
- Access to the `solutions` branch for the separate reference checkout (`../MyAutoWAF-advanced`)
- Because `practice/` is gitignored, your Lesson 10–11 notes stay in your original `MyAutoWAF` checkout; keep `generated/benchmark/scorecard.json` inside the reference checkout for Lesson 13 and save your Lesson 12 scorecard in `../MyAutoWAF/practice/lesson-12/` (or copy your notes into the reference checkout)

## Step 1 · Predict which cases reach the reviewer

The shop can investigate three cases a day across both sites. A broken release arrives before a sustained anomaly. Predict what happens if the reviewer always opens the earliest cases first.

1. **Stateless** flags requests to the synthetic `/unmatched` route.
2. **Stateful** uses the Lesson 3 volume and error checks, then queues incidents chronologically.
3. **Stateful + ranking** prioritizes incidents by the largest number of errors from one network. This is a transparent heuristic.
4. **Ranking + AI review** adds scripted reviewer votes and checks citations off the request path on the exact same ranked alert queue produced by **Stateful + ranking**. No live model is needed.

> **Scope note:** In the current `solutions` benchmark, scripted AI reviewer votes evaluate **explanation verification and workflow cost** on the exact same ranked alert queue — they **cannot influence incident or campaign recall**. Measuring whether AI improves detection recall would require a redesigned experiment where reviewer decisions alter queue selection or rule eligibility.

All four use the same incident cap, review budget and replay gates. Detection sees only telemetry. The grader uses the separate labels to count missed cases.

## Step 2 · Run the benchmark

Use Python 3.12+ and the reference code on `solutions`. If you are on `main` in a Git clone, run this **once** from the repository root to open a separate lab folder. It leaves your lessons and practice notes in place. If you already have a checkout of `solutions`, open that folder instead.

```bash
ref=solutions
git show-ref --verify --quiet refs/heads/solutions || ref=origin/solutions
git worktree add --detach ../MyAutoWAF-advanced "$ref"
cd ../MyAutoWAF-advanced
```

From the reference checkout, generate a separate 21-day fixture. The first week supplies baseline history. Days 8–14 select a configuration. Days 15–21 test the frozen choice. A campaign crossing a split stops the run so its windows cannot leak between sets.

```bash
python3 scripts/generate_traffic.py --days 21 --seed 42 --out-dir generated/benchmark
python3 -m myautowaf.benchmark generated/benchmark --budget 3
```

Open `generated/benchmark/scorecard.json`. Look at `selected` first, then `test.rows`. Expect these **synthetic test-week results** with seed 42.

| Configuration | Incidents reviewed correctly | Campaigns found | False alerts | Reviews |
| --- | ---: | ---: | ---: | ---: |
| Stateless | 4/8 | 2/6 | 0 | 4 |
| Stateful | 4/8 | 2/6 | 2 | 6 |
| Stateful + ranking | 6/8 | 6/6 | 0 | 6 |
| Ranking + AI review | 6/8 | 6/6 | 0 | 6 |

The four-window pattern contributes two incidents to one campaign. Finding one part earns campaign credit while the other part can still be missed. The ranked queue finds every campaign and misses two incidents. In this benchmark design, `Ranking + AI review` matches `Stateful + ranking` on incident and campaign recall by construction: the scripted AI reviewer evaluates explanation verification and workflow cost (18 calls) on the exact same ranked alert queue and cannot alter recall, so validation selects `stateful+ranking`. Testing whether AI improves detection recall would require a redesigned experiment where reviewer decisions alter queue selection or rule eligibility.

**Check the trade-off.** Compare `withheld` and `incident_hits`. All six ranked proposals fail replay in the test week because similar traffic already occurred in the history. A good alert can still have no safe rule. Require zero safety overrides and zero affected legitimate journeys for selection. A journey here means one synthetic client per site per day.

## Step 3 · Separate latency from investigation time

Read `samples` and `p50_ms`, `p95_ms`, `p99_ms` for each row. Each configuration times 62,604 local predicate or counter operations. These numbers exclude network, database and origin latency. Timer overhead can dominate small samples. `investigation_ms` totals background checks for the reviewed queue. `first_alert_seconds` measures each detected incident’s delay to the closing window using fixture timestamps.

Check the nearest-rank calculation with fixed inputs. CI checks arithmetic and ordering without enforcing hardware-specific times.

```bash
python3 - <<'PY'
from myautowaf.benchmark import percentile_ms
samples = [1.8, 2.0, 2.1, 2.2, 2.4, 2.5, 2.7, 3.0, 3.4, 4.1]
print([percentile_ms(samples, p) for p in (50, 95, 99)])
PY
```

Expect `[2.4, 4.1, 4.1]`. With ten samples, both upper percentiles select the largest value.

## Step 4 · Save your scorecard

Save the four rows in `practice/lesson-12/benchmark.md` alongside your chosen configuration, model calls, unsupported explanations and affected journeys. Divide false alerts by 14 zone-days. Keep the generated scorecard for Lesson 13.

**Self-check.** Why can 100% campaign recall coexist with 75% incident recall? Which result would justify paying for the extra reviews? Explain both answers using your rows.

---

Previous · [11. Tiered investigation](11-tiered-investigation.md) | [Course overview](../README.md) | Next · [13. End-to-end case capstone](13-capstone.md)
