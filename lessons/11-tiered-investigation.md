# 11. Tiered investigation

Advanced · optional local track · [MyAutoWAF learning project](../README.md)

**Goal** — Separate fast inline request checks from background investigation, and inspect the full `05:00–05:10 UTC` shop error burst (`55` errors in `69` requests) with and without a trusted release record. *(An optional deployment extension at the end checks shadow-policy isolation in Lesson 9A.)*

## Before you start · The big picture

The guard at the shop door must never stop the line to phone the warehouse or ask an assistant for a long report. Fast door checks handle active rules, timers, and the stop switch immediately. Behind the counter, a background desk checks the incident logbook and the maintenance board—and if a new shelf rollout happened two minutes earlier, it hands that clue to the manager without waiving any door-safety check.

**Tiered investigation** keeps model calls completely off the HTTP request path:
1. **Immediate tier (HTTP path):** Active demo rules, expiry, and the global stop switch only.
2. **Background tier:** Incident history, origin health, and trusted deployment/maintenance records (`deployments.jsonl`), sharing one evidence snapshot across both reviewers.
3. **Optional AI review:** Investigates unresolved causes using scripted or local responses; disagreements escalate to a human, and timeouts or unsupported claims fall back to a verified template.

```mermaid
flowchart LR
    R["HTTP request"] --> T1["Immediate tier (rules, expiry, stop — no AI)"]
    T1 --> O["Origin response"]
    O -. "async" .-> T2["Background tier (history + deployments.jsonl)"]
    T2 --> T3["Optional AI review (disagree/invalid -> human + template)"]
```

## What you need

- Python 3 (standard library only — no cloud account or live LLM required)
- Save your lab notes in `practice/lesson-11/`

---

![A release changes the investigation context while the replay gate stays closed.](../assets/anim-11-context.svg)

## Step 1 · Generate the dataset and count the full `05:00–05:10 UTC` window

Generate the deterministic 8-day dataset (`seed=42`) and inspect **every** `shop.test` request on `2026-01-08` from `05:00` inclusive to `05:10` exclusive UTC:

```bash
python3 scripts/generate_traffic.py --days 8 --seed 42 --out-dir generated
python3 - <<'PY'
import json
from collections import Counter
from pathlib import Path

events = [json.loads(l) for l in Path("generated/events.jsonl").read_text().splitlines()]
window = [
    e for e in events
    if e["zone"] == "shop.test"
    and "2026-01-08T05:00:00Z" <= e["ts"] < "2026-01-08T05:10:00Z"
]
by_status = Counter(e["status"] for e in window)
errors = sum(1 for e in window if e["status"] >= 400)
print(f"Total: {len(window)}, Errors: {errors}, Statuses: {dict(sorted(by_status.items()))}")

deps = [json.loads(l) for l in Path("generated/deployments.jsonl").read_text().splitlines()]
available = [d for d in deps if d["zone"] == "shop.test" and d["ts"] <= "2026-01-08T05:10:00Z"]
print("Trusted release records available at decision time:", available)
prior = [e for e in events if e["zone"] == "shop.test" and e["ts"] < "2026-01-08T00:00:00Z"]
ordinary = [e for e in window if e["status"] < 400]
for name, rows in [("ordinary now", ordinary), ("prior", prior)]:
    print(name, sum(e["route"] == "/products/{id}" for e in rows), "of", len(rows))
PY
```

**Expected output:**
- **`55` errors in `69` requests** (`28` HTTP `500`s, `27` HTTP `404`s, and `14` HTTP `200`s).
- Notice why you must count the **full window**: filtering by the `broken_deploy` label would wrongly drop the `14` ordinary `200` requests!
- `deployments.jsonl` shows trusted record `rel-shop-d8` at `2026-01-08T04:58:00Z` on `/products/{id}` (two minutes before the burst).

---

## Step 2 · Compare the investigation with and without deployment context

Predict first: if a trusted deployment record appears 2 minutes before `55` errors on `/products/{id}`, should the anomaly disappear or should replay gates be waived?

- **Without deployment context:** Lesson 3 returns `REVIEW` because 69 requests exceed three times the median of 16 and `55/69 = 79.7%` are errors; cause is `unknown`. A broad rule on `/products/{id}` fails replay (matches **8 of 14** ordinary requests now and **8,906 of 20,128** prior requests) → **rule withheld, incident stays open**.
- **With trusted deployment context (`rel-shop-d8` at `04:58 UTC`):** The anomaly **stays visible**, every replay gate **still applies** (rule remains withheld), and the reviewer now has a concrete, decision-time hypothesis to check first (*"Catalog product template rollout on `/products/{id}` 2 minutes prior"*).

---

## Step 3 · Mini-project: save your tiered investigation comparison

Create `practice/lesson-11/investigation.md` containing:
1. The exact full-window counts (`69` total, `55` errors: `28 × 500`, `27 × 404`, `14 × 200`) and why label-only filtering distorts the denominator.
2. Side-by-side comparison of the investigation **without** vs. **with** `rel-shop-d8` (showing what changes and what stays locked).
3. One sentence explaining why model calls stay off the HTTP request path and why a release record cannot waive a replay gate.

Carry this decision-time deployment check into Lesson 13. Treat a release as a possible cause only within the 30 minutes before the incident. Older records can still appear in the timeline.

> **Handoff to Lesson 12:** Lessons 10–11 run on `main`. Lesson 12 opens a separate `solutions` reference checkout (`../MyAutoWAF-advanced`) with `git worktree` so your notes in `practice/` stay untouched.

---

## Quick self-check (optional)

1. Why did `05:00–05:10 UTC` contain `69` requests instead of `55`?
2. Can a trusted deployment record automatically waive a failed replay gate?
3. Why must background investigation and AI review stay off the HTTP request path?

<details>
<summary>Answers & explanations</summary>

1. Because `14` ordinary `200` requests arrived in the same ten-minute window alongside the `55` error responses.
2. **No.** Deployment context helps a human prioritize what to check, while every replay safety gate remains mandatory.
3. Inline request handling must stay fast and deterministic; slow lookups or model timeouts must never block or alter origin responses.

</details>

- [ ] I reproduced `55` errors in `69` requests (`28 × 500`, `27 × 404`, `14 × 200`) and located `rel-shop-d8`.
- [ ] I saved my comparison in `practice/lesson-11/investigation.md`.

---

## Optional deployment extension · Shadow policy isolation (requires Lesson 9A)

This extension is independent of the core lesson above. If you have Docker running from [Lesson 9A](09-deployment.md), test a candidate policy in **shadow mode** (`WAF_SHADOW_RULE=missing_stock`) and confirm `X-WAF-Shadow` records what the rule *would* have done without changing `X-WAF-Decision`, origin responses, active timers, or enforcement counts. In [9B](09b-independent-cloud.md) and [9C](09c-website-onboarding.md), clear `WAF_SHADOW_RULE=` to roll back.

---

Previous · [10. Connect incidents across time](10-incident-links.md)  |  [Course overview](../README.md)  |  Next · [12. Benchmark four WAF configurations](12-benchmark.md)
