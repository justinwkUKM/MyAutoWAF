# 13. End-to-end case capstone

Advanced · optional local track · [MyAutoWAF learning project](../README.md)

**Goal** — Reconstruct a real decision within the synthetic lab. Lesson 8 taught you when to retire a simulated rule. Here you must first prove which rule qualified, which evidence supported it and what survived a restart.

![A linked incident goes through review. A narrow rule retires and a broad rule never starts.](../assets/anim-13-capstone.svg)

## What you need

- The Lesson 12 `solutions` reference checkout (`../MyAutoWAF-advanced`) with `generated/benchmark/scorecard.json` already inside it
- Your notes from Lessons 10–12: because `practice/` is gitignored, read them from your original checkout (for example, `../MyAutoWAF/practice/lesson-10/incident-links.md`, `../MyAutoWAF/practice/lesson-11/investigation.md`, and `../MyAutoWAF/practice/lesson-12/benchmark.md`) or copy them into the reference checkout
- Python 3.12+ (Step 1 regenerates the 8-day `seed=42` fixture fresh inside `generated/` — no Docker or live model required)
- Save your final case file in `../MyAutoWAF/practice/lesson-13/capstone.md` (keeping all your notes together in the original checkout)

## Step 1 · Identify the linked case

Stay in the [Lesson 12 reference checkout](12-benchmark.md) with `generated/benchmark/scorecard.json` available. Run the separate eight-day fixture used in Lesson 11. It has seven ordinary days of history. The repeated scenarios in the 21-day benchmark have different history, so replay can reach a different conclusion.

```bash
python3 scripts/generate_traffic.py --days 8 --seed 42 --out-dir generated
python3 -m myautowaf.capstone save generated
```

Open `generated/case.json` and follow the timestamps in order.

1. The selected configuration finds a three-window shop incident from **10:00 to 10:30 UTC** with 246 errors in 354 requests. Compare its three baselines with Lesson 3.
2. The 04:58 release was recorded by decision time. It falls outside this lab’s 30-minute context window, so it stays visible as an earlier record without becoming a likely explanation.
3. The next incident ends at **10:40**. Only then does the link exist. Check its two routes, error class and six-hour expiry.
4. The lab groups requests by fingerprints that account for at least 80% of errors in a window. It tests a separate network (ASN) rule. The candidate matches 285 of 285 requests in that cohort, zero of the other 69 current requests and zero of 20,128 historical requests. The cohort is a hypothesis, and coverage alone cannot establish safety on a new site.

## Step 2 · Restore the approved simulation

The lab reviewer is scripted. Its audit entry binds the exact replay to the rule, evidence version, incident and zone. Read the `simulation.log` entries for activation and the rollback drill at minute 12. Predict the rule state at minutes 11 and 14.

```bash
python3 -m myautowaf.capstone verify generated
```

A fresh process restores the saved links and simulator, repeats the investigation with the explanation model offline and compares it with the saved case. Expect `recommended fallback`, 246 errors in 354 requests, and `activated` followed by `rollback`. The rule was active at minute 11 and retired at minute 14. Retrying the rollback must leave the log unchanged.

## Step 3 · Repeat with a site-wide rule

Keep the traffic fixed. Predict how broadening the candidate changes the current and historical matches.

```bash
python3 -m myautowaf.capstone save generated --broad
python3 -m myautowaf.capstone verify generated --broad
```

Open `generated/withheld.json`. The site-wide rule also matches all 69 other current requests and all 20,128 historical requests. Expect `withheld fallback` after restart. The log contains `blocked_policy` and the rule table stays empty. Both runs are offline and leave the deployment labs untouched.

## Step 4 · Submit one auditable case file

Save `../MyAutoWAF/practice/lesson-13/capstone.md` (or `practice/lesson-13/capstone.md` if you copied your notes into the reference checkout) with your selected configuration, incident timeline, link evidence, release context, both replay decisions and the two restart outcomes. Include the reviewer submission ID and one sentence explaining why the earlier incident could not have used the later link.

**Self-check.** If a history receipt disappeared, which step should prevent activation? How would you distinguish a retired rule from one that never ran? Check the replay reasons and saved simulation log.

---

Previous · [12. Benchmark four WAF configurations](12-benchmark.md) | [Course overview](../README.md)
