# MyAutoWAF · Learn to build a stateful web application firewall

[![CI](https://github.com/justinwkUKM/MyAutoWAF/actions/workflows/ci.yml/badge.svg)](https://github.com/justinwkUKM/MyAutoWAF/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](https://www.python.org/)

*An open-source, hands-on laboratory for building, evaluating, and safely deploying stateful web application firewall policies.*

Two websites each receive **120 requests in ten minutes**. One needs a closer look. Every decision in this course comes back to two questions: **How unusual is this traffic?** and **What would happen to ordinary visitors if we applied this rule?**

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

Each lesson follows one clear, linear flow so you can move straight through without getting lost:

1. **The big picture** — Everyday analogy, core theory, a short looping animation, and a flow diagram.
2. **Step-by-step tutorial** — Copy-pasteable commands, SQL, or Python snippets with expected outputs at every step.
3. **Mini-project & quick self-check** — Save a short lab note in `practice/lesson-0N/` and test yourself with a compact quiz at the end.
4. **Second-pass build spec (collapsible)** — Full-application architecture requirements tucked at the bottom for when you build the complete system after Stage 4.

**Keep your work.** Save each lesson’s mini-project inside `practice/lesson-0N/` (gitignored by default). Use fictional data and leave secrets out of your notes.

## How the eight core stages connect

The eight core stages use **alert-only observation and offline replay**. Before recommending a rule to a reviewer, replay it against seven days of saved traffic to check how it would affect ordinary users. The optional deployment lab uses a separate demo shop for live requests.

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

## Follow the course

**Course map** — Choose your path after the core stages; the deployment and advanced local tracks are independent optional paths:

- **Optional primer:** Lesson 0
- **Core path:** Lessons 1–8 (local, alert-only or simulated)
- **After Lesson 8, choose either optional path:**
  - **Deployment path:** `9A → 9B → 9C`
  - **Advanced local path:** `10 → 11` (on `main`) → switch to the `solutions` reference checkout → `12 → 13`

### Core track (0–8 · local, alert-only or simulated)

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

### Optional deployment labs (9A–9C · live demo shop)

| Stage | Level | What you’ll do |
| --- | --- | --- |
| [9A. Local deployment](lessons/09-deployment.md) | Moderate | Understand the reverse proxy using Docker Compose. |
| [9A optional extension. Add a threat-intelligence feed](lessons/09a-threat-intelligence.md) | Advanced | Extend the local deployment with IP feed shadow review, proxy attribution and optional enforcement. No cloud account needed. |
| [9B. Independent cloud deployment](lessons/09b-independent-cloud.md) | Advanced | Deploy the website first, then MyAutoWAF as a separate Cloud Run service with Cloud SQL for PostgreSQL. |
| [9C. Website onboarding](lessons/09c-website-onboarding.md) | Advanced | Connect an existing shop through DNS and HTTPS, restrict direct access and rehearse rollback. |

### Optional advanced local track (10–13 · no cloud account required)

Start after Lesson 8 without doing `9A–9C`. Lessons 10–11 run on `main`. Before Lesson 12, open a separate `solutions` reference checkout (`../MyAutoWAF-advanced`, shown in Lesson 12) with Python 3.12+ and Git. Carry forward your saved notes from `practice/lesson-10/` and `practice/lesson-11/` plus `generated/benchmark/scorecard.json` from Lesson 12; Lesson 13 regenerates the 8-day `seed=42` fixture fresh inside the reference checkout. The benchmark and capstone run locally without Docker or a model.

| Stage | Level | What you’ll do |
| --- | --- | --- |
| [10. Connect incidents across time](lessons/10-incident-links.md) | Advanced | Model expiring, corroborated incident links in Python (plus optional 9A PostgreSQL check). |
| [11. Tiered investigation](lessons/11-tiered-investigation.md) | Advanced | Inspect the full `05:00–05:10` window (`55/69` errors) with release context (plus optional 9A shadow extension). |
| [12. Benchmark four WAF configurations](lessons/12-benchmark.md) | Advanced | Compare stateless, stateful, ranking and AI review on recall, latency (`p50`/`p95`/`p99`) and workload. |
| [13. End-to-end case capstone](lessons/13-capstone.md) | Advanced | Assemble one auditable case file and verify offline + restart invariance. |

**First session** — New to WAFs? Start with the ten-minute [Lesson 0 primer](lessons/00-stateless-waf.md). Otherwise start with [lesson 1](lessons/01-events.md) — you can pause after Step 5 (querying your saved events) for a short session, then finish the Step 6 import receipt when you’re ready.

## See MyAutoWAF in action

Start with [9A](lessons/09-deployment.md) to see a harmless marker and a burst of stock checks produce different decisions. Docker runs everything locally. You can finish this lesson without a cloud account.

In [9B](lessons/09b-independent-cloud.md), the website is already running when you add the WAF. Change a WAF rule and prove the website revision stayed the same. In [9C](lessons/09c-website-onboarding.md), give that website a test domain and verify that visitors cannot skip the WAF. Both cloud lessons use your own Google sign-in and a billing-enabled sandbox. Only 9C requires a domain you control.

## Scope & capability matrix

MyAutoWAF separates live teaching components, complete reference code, and offline student exercises so you always know what is running for real versus simulated locally:

| Track / Surface | Status | Where it lives | What it actually runs |
| --- | --- | --- | --- |
| **Live teaching proxy & demo storefront (`9A`, optional `9B–9C`)** | **Implemented live** (limited local demo scenario) | `deployment/`, `storefront/` on `main` | Docker Compose reverse-proxy WAF protecting the PostgreSQL-backed *Forma* storefront locally (plus optional Google Cloud Run + Cloud SQL deployment labs in `9B–9C`). Not a production edge WAF. |
| **Reference engine, benchmark & capstone (`12–13`)** | **Reference implementation** | [`solutions` branch](https://github.com/justinwkUKM/MyAutoWAF/tree/solutions) | Complete pure-Python `myautowaf/` reference package, deterministic 21-day four-configuration benchmark, auditable capstone runner, and full acceptance suite. |
| **Core lessons (`0–8`) & advanced modeling (`10–11`)** | **Simulated / Student assignment** | `lessons/`, `scripts/generate_traffic.py` on `main` | Offline alert-only exercises, PostgreSQL queries, deterministic synthetic traffic, replay gates, and second-pass build specs saved to your local `practice/` folder. |

## Optional IP threat intelligence

The local proxy can consume the [Agentic IoC Feed](https://ioc.waqasobeidy.com/) high-confidence IP list. It is disabled by default. Enable it in `deployment/.env` with an API key and start in `shadow` mode to review matches before opting into `enforce`. See the [feed setup and safety controls](deployment/google-cloud.md#optional-threat-intelligence-ip-feed). The proxy uses the direct socket peer unless specific trusted proxy CIDRs are configured.

## Repository map

| Path / Branch | Purpose |
| --- | --- |
| [`lessons/`](lessons/00-stateless-waf.md) | All 17 step-by-step lessons (`0`, `1–8`, `9A–9C` plus the optional local threat-feed extension, `10–13`). |
| [`scripts/`](scripts/README.md) | Deterministic synthetic traffic, deployment record, and label generator (`generate_traffic.py`). |
| [`deployment/`](deployment/google-cloud.md) | Local Docker Compose and Google Cloud Run reverse-proxy WAF lab stack (`9A–9C`, plus the optional local threat-feed extension). |
| [`storefront/`](storefront/README.md) | Standalone PostgreSQL-backed demo storefront (*Forma*) to connect behind the WAF in `9A`. |
| [`tests/`](tests/test_generator.py) | Generator regression tests and isolated Docker Compose deployment checks. |
| [`solutions` branch](https://github.com/justinwkUKM/MyAutoWAF/tree/solutions) | Pure-Python reference implementations (`myautowaf/`), walkthroughs, and full acceptance suite. |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) & [`SECURITY.md`](SECURITY.md) | Contribution workflow, branch conventions, defensive scope, and vulnerability reporting. |

## How the project grows

- **First pass.** Follow the numbered exercises. Stages 1–4 build a local report from synthetic data. Stages 5–8 use small practice exercises to explain decisions you’ll later automate. No model or cloud account is required for these exercises.
- **Mini-projects.** Finish each lesson with a small piece of evidence. Your import receipt leads to a baseline worksheet, detector tests, a replay report, an incident file, a ranking scorecard, a review test set and a simulation log.
- **Application build.** Treat the implementation assignments as a second pass. After stage 4, return to the importer and local proxy. Then build the remaining components in order. Keep simulated results separate from measurements.
- **Data storage.** PostgreSQL is the primary database throughout. Keep traffic, detections, decisions and audit history there. The optional background workers come later.
- **Synthetic traffic generator.** When you are ready for multi-attribute replay (stage 4) or multi-week ranking (stage 6), run [`scripts/generate_traffic.py`](scripts/generate_traffic.py) to create deterministic events, window receipts, deployment records and separate grading labels with promotions, broken deployments, verified crawlers, and labeled anomalies.
- **Reference implementations.** After attempting the exercises on your own, you can compare your work against the reference code and test suite on the [`solutions`](https://github.com/justinwkUKM/MyAutoWAF/tree/solutions) branch.
- **Requirements.** For the hands-on lab starting in stage 1, you need Docker with Docker Compose, Python 3.12 or later, and OpenSSL.

The pace is yours. Budget roughly 6–10 days for the build assignments if you already know Python and SQL. Give yourself more time if either is new.

## Related lab and community

To explore what happens after a perimeter breach, try [MyAutoContain](https://github.com/justinwkUKM/MyAutoContain). It covers workload identity, lateral movement detection, and automated containment.

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for contribution guidelines and [`SECURITY.md`](SECURITY.md) for defensive scope and private vulnerability reporting.

The project draws on Cloudflare’s [*Introducing Autonomous WAF: The attack is in the pattern*](https://blog.cloudflare.com/autonomous-waf/) (December 22, 2026) and [DeepMind’s security oversight paper](https://deepmind.google/documents/63/SecurityOversightAgent.pdf) (sections 3, 5, 6 and 9). The examples, thresholds and test data are specific to this lab. The articles do not provide private training data or models.
