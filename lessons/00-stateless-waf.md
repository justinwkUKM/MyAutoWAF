# 0. Stateless vs. stateful WAF

Easy · optional primer · [MyAutoWAF learning project](../README.md)

**Goal** — Distinguish what a stateless WAF catches in a single request from what requires remembering traffic over time.

## Before you start · The big picture

Imagine a guard at the door of the corner shop (`shop.test`) checking every bag against a list of banned items, then immediately forgetting the visit as soon as the door closes. That catches obvious contraband on the spot, but it cannot notice that 100 empty-handed visits just rattled every locked back door in ten minutes.

A **stateless WAF** inspects one HTTP request at a time against known signatures or rules with no memory of earlier traffic. A **stateful WAF** adds a second layer—remembering recent windows and baselines to answer two questions together: **How unusual is this traffic?** and **What would happen to ordinary visitors if we applied this rule?** Production defenses use both together. Here is how that looks inside MyAutoWAF:

![Stateless vs. stateful WAF animation](../assets/anim-00-stateless.gif)

```mermaid
flowchart LR
    R["Incoming HTTP request"] --> SL["Stateless WAF (no memory)"]
    SL -- "Matches bad signature" --> BLK["Caught immediately (e.g. SQLi, ../)"]
    SL -- "Looks syntactically valid" --> ST["Stateful WAF (logbook over time)"]
    ST --> PAT["Spots surges, scans & bursts across windows"]
```

## 1. Check one request at a time

**Key idea** — A stateless rule sees only the single request in front of it.

A stateless WAF looks at parts of one request—its path, query string, headers, or body—and checks them against a list of known attack patterns (called **signatures**). Look at four requests arriving at `shop.test`:

| # | Request | Contains a known bad pattern? | Stateless WAF result |
| --- | --- | --- | --- |
| 1 | `GET /products/42` | No | Allow |
| 2 | `GET /products/42?id=1' OR '1'='1` | Yes (SQL injection pattern) | Flag / block |
| 3 | `GET /../../etc/passwd` | Yes (path traversal `../`) | Flag / block |
| 4 | `GET /admin-backup` (repeated 100×, returning 404) | No (valid HTTP path) | Allow every time |

Requests 2 and 3 carry their own evidence inside a single line. Request 4 looks syntactically ordinary on its own—the suspicious part is the *pattern over time* (100 missing-page hits in ten minutes on a shop that normally sees 20 visits total).

**Practice 0.1 · Worked example** — A `POST /login` with a normal username and password has no attack signature. A stateless check allows it whether it happens once or 120 times in ten minutes.

1. **Easy** — From the table above, which two requests can a stateless WAF catch without any history?
2. **Moderate** — A visitor sends 120 valid `POST /login` requests in ten minutes using different passwords. Explain why a stateless signature check allows all 120.
3. **Challenge** — Give one example of a harmless request that could accidentally trigger a naive stateless rule looking for the word `select` or a single quote `'`.

**Knowledge check** — Does a stateful WAF replace a stateless WAF?

<details>
<summary>Hint · 0.1</summary>

Ask whether you need to see *more than one* request to tell that something is wrong. For the challenge, think of an ordinary customer name or search query.

</details>

<details>
<summary>Solutions and reasoning · 0.1</summary>

1. **Easy** — Requests 2 (`' OR '1'='1`) and 3 (`../`). Each contains an obvious attack signature on its own.
2. **Moderate** — Each individual `POST /login` is syntactically valid and contains no banned characters. Without counting requests across time, the stateless check has no way to know 119 others just arrived.
3. **Challenge** — A search like `/search?q=select+blue+shirt` or a customer name like `O'Connor` can match overly broad SQL-injection substrings, creating a false positive.

**Knowledge check** — No. Stateless rules stop known single-request payloads immediately; stateful detection catches behavioral patterns that only emerge across multiple requests.

</details>

- [ ] I can tell whether an attack can be spotted in one request or requires history.

## 2. See what a tiny stateless check catches and misses

**Key idea** — Simple signatures miss behavioral attacks and can accidentally flag ordinary text.

No installation needed—just Python 3. Run this ten-line stateless check to see both blind spots side by side:

```bash
python3 - <<'PY'
SIGNATURES = ("' or ", "../", "<script>")

requests = [
    ("normal", "GET /products/42"),
    ("sqli", "GET /products/42?id=1' or '1'='1"),
    ("traversal", "GET /../../etc/passwd"),
    ("benign_search", "GET /search?q=o'clock' or later"),
    ("scan_404", "GET /admin-backup"),
]

for label, req in requests:
    hit = any(sig in req.lower() for sig in SIGNATURES)
    print(f"{label:14} {'FLAG' if hit else 'ALLOW'}")
PY
```

Expect `ALLOW`, `FLAG`, `FLAG`, `FLAG`, `ALLOW`. The stateless check caught the SQL injection and path traversal, accidentally flagged a harmless search query (**false positive**), and allowed the missing-page scan (**false negative**).

**Practice 0.2 · Worked example** — Adding a signature only helps if the unwanted traffic contains a distinctive string that ordinary visitors never send.

1. **Easy** — In the script output, which row is a false positive and which row is a false negative?
2. **Moderate** — Add a rule blocking `/admin-backup` to `SIGNATURES`. What happens if the scanner switches to `/old-shop-2025`?
3. **Challenge** — Explain why counting 404 responses over a ten-minute window catches the scanner even when it changes paths every request.

**Knowledge check** — Why can’t you fix every missed attack by adding more URL strings to a stateless blocklist?

<details>
<summary>Hint · 0.2</summary>

Compare blocking a specific path name versus measuring how often a site returns `404` compared with its usual history.

</details>

<details>
<summary>Solutions and reasoning · 0.2</summary>

1. **Easy** — `benign_search` is a false positive (harmless request flagged). `scan_404` is a false negative (unwanted scan allowed).
2. **Moderate** — The scanner bypasses the rule immediately because `/old-shop-2025` is not in `SIGNATURES`.
3. **Challenge** — Windowed error counting looks at the *behavior* (an unusual burst of `404`s relative to the site’s normal baseline) rather than guessing every missing path name in advance.

**Knowledge check** — Attackers can easily rotate paths, parameters, and valid-looking login attempts, while broad string rules risk blocking ordinary users.

</details>

- [ ] I can show one false positive and one false negative of a stateless check.

## 3. How the two layers compare

| Dimension | Stateless WAF | Stateful WAF (Stages 1–8) |
| --- | --- | --- |
| **Memory** | None — inspects one request at a time | Remembers windows, baselines, and prior traffic |
| **Best at** | Known payloads (SQLi, XSS, path traversal) | Surges, 404 scans, credential stuffing, traffic-mix shifts |
| **Main blind spot** | Valid-looking requests sent in unusual patterns | Needs clean history and careful replay to avoid false alarms |
| **Shop analogy** | Bag check at the door | Security desk reading the ten-minute logbook |

You are ready for Stage 1, where you will start building the logbook that makes stateful detection possible.

---

[Course overview](../README.md)  |  Next · [1. Read and store web requests](01-events.md)
