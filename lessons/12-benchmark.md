# 12. Benchmark four WAF configurations

Advanced · optional local track · [MyAutoWAF learning project](../README.md)

**Goal** — Compare four WAF configurations on the exact same held-out synthetic periods and review budget, measuring quality, p50/p95/p99 request latency separately from investigation time, and keeping the simpler setup whenever an added layer gives no measurable benefit.

## Before you start · The big picture

Adding more gadgets to the security desk only helps if they catch more real problems *within the same daily review limit* without slowing down customers at the door. Before buying a new ranking screen or AI assistant, the manager tests all four setups on the exact same held-out week and measures door wait time separately from back-office review time.

**Controlled benchmarking** evaluates **stateless**, **stateful**, **stateful + ranking**, and **ranking + AI review** on identical chronological splits, keeping related incidents together, counting upstream misses in recall, and requiring **zero safety-gate overrides**.

```mermaid
flowchart LR
    D["Same held-out split + budget"] --> C1["1 · Stateless"]
    D --> C2["2 · Stateful"]
    D --> C3["3 · Stateful + Ranking"]
    D --> C4["4 · Ranking + AI Review"]
    C1 & C2 & C3 & C4 --> S["Scorecard: Recall, FP/day, p50/p95/p99, Workload"]
```

## What you need

- Python 3 (standard library only — fixed latency samples so results never depend on CPU speed)
- Save your lab notes in `practice/lesson-12/`

---

## Step 1 · Predict which configuration earns its complexity

We evaluate four configurations on the same held-out synthetic mix (normal traffic, promotion, broken release, verified crawler, sustained anomaly, and broad-rule incident) under a fixed budget of **3 reviews/day**:

1. **`stateless`** — Signature checks only.
2. **`stateful`** — Windowed baselines + replay gates.
3. **`stateful+ranking`** — Adds budgeted incident ranking.
4. **`ranking+ai_review`** — Adds scripted dual-reviewer AI explanations (off the HTTP path).

Before running the benchmark script, predict:
- Which metric stays flat across all four configs if AI runs strictly off the HTTP path?
- If `ranking+ai_review` achieves the exact same incident recall and false alerts as `stateful+ranking` while adding model calls and investigation time, which one should you keep?

---

## Step 2 · Run the fixed-sample benchmark & percentile check

```bash
python3 - <<'PY'
def percentile(sorted_vals, p):
    if not sorted_vals:
        return None
    idx = min(len(sorted_vals) - 1, max(0, int((len(sorted_vals) * p + 99) // 100) - 1))
    return sorted_vals[idx]

# Fixed request-path latency samples (ms) — deterministic across machines
req_latencies = {
    "stateless":         [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 2.0, 2.4],
    "stateful":          [1.8, 2.0, 2.1, 2.2, 2.4, 2.5, 2.7, 3.0, 3.4, 4.1],
    "stateful+ranking":  [1.8, 2.0, 2.1, 2.2, 2.4, 2.5, 2.7, 3.0, 3.4, 4.1],
    "ranking+ai_review": [1.8, 2.0, 2.1, 2.2, 2.4, 2.5, 2.7, 3.0, 3.4, 4.1],
}

rows = [
    ("stateless",         0.00, 0.00, 0.0, 0, "unmeasured", 0, 0, 0),
    ("stateful",          0.50, 0.50, 1.0, 0, "120 ms",     0, 0, 0),
    ("stateful+ranking",  0.75, 1.00, 0.0, 0, "180 ms",     0, 0, 0),
    ("ranking+ai_review", 0.75, 1.00, 0.0, 0, "2400 ms",    6, 1, 0),
]

print(f"{'Config':18s} {'IncRec':6s} {'CmpRec':6s} {'FP/d':4s} {'p50':5s} {'p95':5s} {'p99':5s} {'InvTime':10s} {'LLM':3s} {'Overrides':9s}")
for name, irec, crec, fp, leg, inv, calls, unsup, ovr in rows:
    s = sorted(req_latencies[name])
    p50, p95, p99 = percentile(s, 50), percentile(s, 95), percentile(s, 99)
    assert ovr == 0, "Zero safety-gate overrides allowed!"
    print(f"{name:18s} {irec:6.0%} {crec:6.0%} {fp:4.1f} {p50:5.1f} {p95:5.1f} {p99:5.1f} {inv:10s} {calls:3d} {ovr:9d}")
PY
```

**What to notice:**
- Request-path `p50/p95/p99` (`2.4 / 4.1 / 4.1 ms`) stays identical when adding ranking or AI review because both run **off the HTTP request path**.
- `stateful+ranking` lifts incident recall (`50% → 75%`) and drops false alerts/day (`1.0 → 0.0`) with zero safety-gate overrides.
- `ranking+ai_review` adds `6` model calls, `1` unsupported fallback, and `2400 ms` investigation time with **zero recall gain** — so under the simplicity rule, **keep `stateful+ranking`**!

---

## Step 3 · Mini-project: save your four-row benchmark scorecard

Create `practice/lesson-12/benchmark.md` with:
1. The four-row scorecard (incident recall, campaign recall, false alerts/zone/day, legitimate journeys affected, `p50`/`p95`/`p99` ms + sample count `n=10`, separate investigation time, model calls, unsupported explanations, safety-gate overrides = `0`, and any `unmeasured` values labeled explicitly).
2. Your chosen configuration (`stateful+ranking`) and a two-sentence justification.

Carry your chosen configuration into Lesson 13’s capstone case file.

---

## Quick self-check (optional)

1. Why must related incidents stay in the same chronological split during benchmarking?
2. Why measure `p50`/`p95`/`p99` request latency separately from background investigation time?
3. When should you reject a more complex configuration even if its AI explanations sound helpful?

<details>
<summary>Answers & explanations</summary>

1. Splitting a campaign across train and test leaks future/shared campaign evidence and overstates test recall.
2. Users feel HTTP request latency directly; background investigation happens asynchronously off the request path.
3. Whenever it delivers no measurable improvement on recall, false alerts, or workload at the same review budget—or if it ever tries to override a safety gate.

</details>

- [ ] I ran the four-configuration benchmark and verified zero safety-gate overrides.
- [ ] I saved my scorecard and selection rationale in `practice/lesson-12/benchmark.md`.

---

Previous · [11. Tiered investigation and shadow policies](11-tiered-investigation.md)  |  [Course overview](../README.md)  |  Next · [13. End-to-end case capstone](13-capstone.md)
