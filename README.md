# MyAutoWAF · Learn to build a stateful web application firewall

Two websites each receive **120 requests in ten minutes**. One needs a closer look. How would you tell which one?

In this learning project you’ll start with a small comparison and work up to a system that reviews traffic over time. A web application firewall (WAF) examines requests to a web application. *Stateful* means it remembers earlier activity. MyAutoWAF starts in alert-only mode. You’ll work with made-up traffic on your own computer, creating the lab and application files step by step as you go.

![Stateless WAF vs. Stateful WAF comic](assets/comic-stateless-vs-stateful.jpg)

## Start here · Your first decision in five minutes

No installation needed. A **window** is a period of time. Each number below counts requests in one ten-minute window. A **zone** is one site.

| Zone | Earlier windows | Latest window | Errors in latest window |
| --- | --- | ---: | ---: |
| Shop | 18, 20, 22 | 120 | 100 |
| Docs | 115, 120, 125 | 120 | 0 |

1. Pick the middle number in each sorted history. That’s the **median**, our first estimate of normal traffic.
2. Divide the latest count by the median. Which site changed more?
3. Divide errors by the latest count. Which site has errors on at least half its requests?
4. Write down your decision before checking the answer.

<details>
<summary>Check your reasoning</summary>

The shop received six times its usual traffic (120 ÷ 20). About 83% of its requests returned errors (100 ÷ 120). The docs site received its usual volume (120 ÷ 120) with zero errors. **Review the shop.** A broken deployment could also explain those errors, so the alert alone cannot establish an attack.

![Per-site baseline comparison: Shop vs. Docs animation](assets/anim-02-baselines.gif)

</details>

**Change one thing.** Suppose the shop still has 120 requests but only 12 errors. Our first detector requires both a threefold increase and at least 50% errors. Would it still alert? Work out the new fraction, then check your prediction in stage 3.

## How to practice

The eight lessons contain **40 practice sections, 120 exercises and eight mini-projects** (plus an optional [Lesson 0 primer](lessons/00-stateless-waf.md) on stateless vs. stateful WAFs). Each section starts with one idea and a worked example. Choose your pace.

1. **Easy** — Use the example to answer a question or reproduce a result.
2. **Moderate** — Change one input and predict what will happen before you try it.
3. **Challenge** — Handle an edge case, design a test or defend a decision.
4. **Knowledge check** — Explain the idea in your own words. Open **Hint** if you get stuck, then expand **Solutions and reasoning** to compare your answer. Design questions can have more than one good answer.

Tick the skill checkbox only when you can explain your result. The hint numbers identify the lesson and practice section. For example, 2.3 is the third practice section of lesson 2. If your editor displays the answers immediately, use the rendered Markdown preview.

**Keep your work.** From the project directory, run `mkdir -p practice` once. Save your mini-projects there. Use one short entry per experiment with your prediction, observed result and explanation. Use fictional data and leave secrets out of your notes.

## How the eight stages connect

MyAutoWAF starts in **alert-only mode** and never modifies live traffic. Before recommending any rule to a reviewer, it replays the rule against seven days of saved traffic to protect ordinary users:

![Broad Rule vs. Narrow Rule with 7-Day Replay comic](assets/comic-rule-replay.jpg)

Each stage adds one layer on top of PostgreSQL:

```mermaid
flowchart LR
    subgraph S1["1 · Observe & Store"]
        P["Observe-only proxy / JSONL importer"] --> DB[("PostgreSQL (myautowaf)")]
    end
    subgraph S23["2–3 · Baseline & Detect"]
        DB --> W["10-min UTC windows & median/MAD baselines"]
        W --> D["Anomaly candidates & grouped incidents"]
    end
    subgraph S45["4–5 · Replay & Review"]
        D --> R["7-day historical rule replay & safety gates"]
        R --> UI["Human review queue & audit log"]
    end
    subgraph S68["6–8 · Rank, Explain & Simulate (Offline)"]
        D --> ML["Chronological ML ranker"]
        R --> AI["Local LLM review + verified fallback"]
        UI --> SIM["Offline temporary-rule simulator"]
    end
```

## Follow the eight stages

| Stage | Level | What you’ll do |
| --- | --- | --- |
| [0. Stateless vs. stateful WAF](lessons/00-stateless-waf.md) | Easy · optional | Compare single-request signature rules with stateful pattern detection. |
| [1. Read and store web requests](lessons/01-events.md) | Easy | Read one request and save a week of examples in PostgreSQL. |
| [2. Learn what normal looks like](lessons/02-baselines.md) | Easy | Compare two sites using ten-minute windows. |
| [3. Decide when to raise an alert](lessons/03-detection.md) | Moderate | Write and test a detector in Python. |
| [4. Replay a proposed rule](lessons/04-replay.md) | Moderate | Count who else a rule would affect. |
| [5. Review an incident](lessons/05-review.md) | Moderate | Trace a decision from evidence to an audit record. |
| [6. Measure whether ranking helps](lessons/06-ranking.md) | Advanced | Compare two rankings under the same review budget. |
| [7. Check an AI explanation](lessons/07-explanations.md) | Advanced | Reject explanations that invent evidence. |
| [8. Simulate a temporary rule](lessons/08-simulation.md) | Advanced · optional | Test expiry, rollback and the stop switch offline. |

**First session** — New to WAFs? Start with the ten-minute [Lesson 0 primer](lessons/00-stateless-waf.md). Otherwise start with [lesson 1](lessons/01-events.md), stop after finding event 1 if you want a short session, and continue with the design exercises and the import receipt when you’re ready.

## How the project grows

- **First pass.** Follow the numbered exercises. Stages 1–4 build a local report from synthetic data. Stages 5–8 use small practice exercises to explain decisions you’ll later automate. No model or cloud account is required for these exercises.
- **Mini-projects.** Finish each lesson with a small piece of evidence. Your import receipt leads to a baseline worksheet, detector tests, a replay report, an incident file, a ranking scorecard, a review test set and a simulation log.
- **Application build.** Treat the implementation assignments as a second pass. After stage 4, return to the importer and local proxy. Then build the remaining components in order. Keep simulated results separate from measurements.
- **Data storage.** PostgreSQL is the primary database throughout. Keep traffic, detections, decisions and audit history there. The optional background workers come later.
- **Synthetic traffic generator.** When you are ready for multi-attribute replay (stage 4) or multi-week ranking (stage 6), run [`scripts/generate_traffic.py`](scripts/generate_traffic.py) to create deterministic `events.jsonl` and separate `labels.jsonl` fixtures with promotions, broken deployments, verified crawlers, and labeled anomalies.
- **Reference implementations.** After attempting the exercises on your own, you can compare your work against the reference code and test suite on the [`solutions`](https://github.com/justinwkUKM/MyAutoWAF/tree/solutions) branch.
- **Requirements.** For the hands-on lab starting in stage 1, you need Docker with Docker Compose, Python 3.12 or later, and OpenSSL.

The pace is yours. Budget roughly 6–10 days for the build assignments if you already know Python and SQL. Give yourself more time if either is new.

The project draws on Cloudflare’s [*Introducing Autonomous WAF: The attack is in the pattern*](https://blog.cloudflare.com/autonomous-waf/) (December 22, 2026). The examples, thresholds and test data are specific to this lab. The article does not provide Cloudflare’s private training data or models.
