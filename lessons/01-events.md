# 1. Read and store web requests

Easy · [MyAutoWAF learning project](../README.md)

**Goal** — Start a local PostgreSQL database, import a week of synthetic web requests twice, and see firsthand how `(zone, event_id)` stops duplicate imports from inflating counts.

## Before you start · The big picture

Think of a corner shop (`shop.test`) and a public library (`docs.test`) that each hand out numbered paper tickets (`#1, #2, #3…`) at the door. If shop ticket `#7` gets scanned twice by mistake, the logbook must still count only one visit—yet library ticket `#7` is a completely different visit.

In a stateful WAF, reliable telemetry starts with **idempotent event identity**: keying every stored row by `(site, event_id)` ensures retries never inflate traffic counts while keeping separate sites independent. Here is how that works inside PostgreSQL:

![Idempotent event identity animation](../assets/anim-01-events.gif)

```mermaid
flowchart LR
    A["Shop Ticket #7 (x2)"] --> C["Logbook · Key: (Site, ID)"]
    B["Library Ticket #7"] --> C
    C --> D["2 saved rows (duplicate skipped)"]
```

## What you need

- **Docker** (running) with Docker Compose
- **Python 3.12+** and **OpenSSL**
- **Port `55432`** free on your machine
- Open a terminal (macOS, Linux, or WSL) in the `MyAutoWAF` repository root (the folder containing `README.md` and `lessons/`).

> **Tip:** Copy each `bash` block as a whole (including lines containing only `SQL` when present). Save any lab notes in `practice/lesson-01/`.

---

## Step 1 · Read one event

Every HTTP request and response between a browser and a website is recorded as one **event** row:

| Site (`zone`) | Event ID (`event_id`) | Time in UTC (`ts`) | Status (`status`) | Group (`cohort`) |
| --- | ---: | --- | ---: | --- |
| `shop.test` | `1` | `2026-01-01 00:00:01` | `200` | `regular` |

- **`zone` + `event_id`** together uniquely identify the request (`shop.test` event `1` and `docs.test` event `1` are two different events).
- **`status`** is the HTTP response code (`200` = OK, `404` = page not found). A single `404` does **not** prove an attack—it could just be an old bookmark.
- **`cohort`** is a synthetic label we will use in Stage 4 to compare rules.

---

## Step 2 · Set up Python and your local password

Run these commands from the `MyAutoWAF` root folder to create an isolated virtual environment, install `psycopg` and `pytest`, and generate a random local database password in `.env`:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install "psycopg[binary]>=3.2,<4" pytest
test -e .env || (umask 077 && openssl rand -hex 24 | sed 's/^/POSTGRES_PASSWORD=/' > .env)
```

**Verify Step 2:**

```bash
python --version
git check-ignore -v .env .venv/
```

- Expect Python `3.12` or newer.
- Expect `.gitignore` to match both `.env` and `.venv/` so your local password is never committed to Git.

---

## Step 3 · Create `compose.yaml` and start PostgreSQL

Create a file named `compose.yaml` in the `MyAutoWAF` root folder with this exact content:

```yaml
services:
  db:
    image: postgres:17-alpine
    environment:
      POSTGRES_DB: myautowaf
      POSTGRES_USER: lab
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in .env}
    ports:
      - "127.0.0.1:55432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U lab -d myautowaf"]
      interval: 2s
      timeout: 3s
      retries: 20
volumes:
  pgdata: {}
```

Start PostgreSQL and test the connection:

```bash
docker compose up -d --wait db
docker compose exec -T db psql -U lab -d myautowaf -c 'SELECT current_database(), current_user;'
```

**Expected output:**

```text
 current_database | current_user
------------------+--------------
 myautowaf        | lab
(1 row)
```

> **Troubleshooting:** If startup fails, run `docker compose logs db`. If port `55432` is already in use, change `"127.0.0.1:55432:5432"` to another port (such as `55433`) and use the same port in `demo.py` in Lesson 3.

---

## Step 4 · Create `tutorial.sql` and import events twice

Create a file named `tutorial.sql` in the `MyAutoWAF` root folder. It creates the `tutorial.events` table with `PRIMARY KEY (zone, event_id)` and inserts **7 days of normal history (1,008 ten-minute windows) plus 1 observation window on Day 8**:

- `docs.test`: `120` requests (`200`) in every window.
- `shop.test`: `20` requests (`200`) in every historical window, jumping to `120` requests (`100` of them `404`s) in the final window.

```sql
CREATE SCHEMA IF NOT EXISTS tutorial;
CREATE TABLE IF NOT EXISTS tutorial.events (
    zone text NOT NULL,
    event_id bigint NOT NULL,
    ts timestamptz NOT NULL,
    status smallint NOT NULL CHECK (status BETWEEN 100 AND 599),
    cohort text NOT NULL,
    PRIMARY KEY (zone, event_id)
);
CREATE INDEX IF NOT EXISTS events_zone_time
    ON tutorial.events (zone, ts);

-- Seven days of history plus the first window on day eight.
INSERT INTO tutorial.events
SELECT z.zone, w * 1000 + n,
       timestamptz '2026-01-01 00:00+00'
           + w * interval '10 minutes' + n * interval '1 second',
       CASE WHEN z.zone = 'shop.test' AND n > 20 THEN 404 ELSE 200 END,
       CASE WHEN z.zone = 'shop.test' AND n > 20 THEN 'group-x' ELSE 'regular' END
FROM (VALUES ('shop.test', 20), ('docs.test', 120)) AS z(zone, usual)
CROSS JOIN generate_series(0, 1008) AS windows(w)
CROSS JOIN LATERAL generate_series(1,
    CASE WHEN w = 1008 THEN 120 ELSE z.usual END
) AS requests(n)
ON CONFLICT (zone, event_id) DO NOTHING;
```

Run the import **twice** in a row:

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < tutorial.sql
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < tutorial.sql
```

**Expected output:**
- **First run:** `INSERT 0 141360` (`1008 × (20 + 120) + 120 + 120 = 141,360` rows).
- **Second run:** `INSERT 0 0` (notices about existing tables are normal).

**Why this matters:** Because every row is keyed by `(zone, event_id)` and the insert uses `ON CONFLICT (zone, event_id) DO NOTHING`, retrying the same import never double-counts traffic.

---

## Step 5 · Query your saved events

Run these three short queries in order to verify how `zone` and `event_id` behave.

### 5a. Find event `1` on both sites

```bash
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
SELECT zone, event_id, ts, status, cohort
FROM tutorial.events
WHERE event_id = 1
ORDER BY zone;
SQL
```

**Expected:** 2 rows — one for `docs.test` and one for `shop.test`, both status `200`. The same `event_id` is valid on two different sites.

### 5b. Find event `21` (docs only)

```bash
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
SELECT zone, event_id, ts, status, cohort
FROM tutorial.events
WHERE event_id = 21
ORDER BY zone;
SQL
```

**Expected:** 1 row (`docs.test` only), because `shop.test` normally has only 20 requests per window.

### 5c. Count `404` missing pages per site (keeping zeros visible)

```bash
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
SELECT zone,
       count(*) AS total_requests,
       count(*) FILTER (WHERE status = 404) AS missing_pages
FROM tutorial.events
GROUP BY zone
ORDER BY zone;
SQL
```

**Expected:**
- `docs.test`: `121080` total, `0` missing pages
- `shop.test`: `20280` total, `100` missing pages

Using `FILTER (WHERE status = 404)` keeps `docs.test` visible with `0` instead of dropping it like an outer `WHERE status = 404` would.

---

## Step 6 · Mini-project: write a repeatable import receipt

Save a tiny 4-line test file in `practice/lesson-01/events.jsonl` (3 valid rows with one duplicate, plus 1 invalid row missing `zone`):

```bash
mkdir -p practice/lesson-01
cat <<'JSONL' > practice/lesson-01/events.jsonl
{"zone":"shop.test","event_id":1,"status":200}
{"zone":"docs.test","event_id":1,"status":200}
{"zone":"shop.test","event_id":1,"status":200}
{"event_id":2,"status":200}
JSONL
```

Now create `practice/lesson-01/import-check.md` and record:
1. Your expected receipt for **Run 1** into an empty table (`inserted`, `duplicate`, `invalid`).
2. Your expected receipt for **Run 2** of the exact same file.
3. One sentence explaining why a retry cannot inflate a site’s traffic count.

<details>
<summary>Check your expected receipts</summary>

- **Run 1:** `2 inserted, 1 duplicate, 1 invalid` (total = 4)
- **Run 2:** `0 inserted, 3 duplicates, 1 invalid` (total = 4)
- **Why:** Invalid rows are rejected before checking keys, and valid retries match the existing `(zone, event_id)` key so they are skipped.

</details>

**Pausing the lab:** When you want to stop PostgreSQL, run `docker compose stop db`. Resume anytime with `docker compose up -d --wait db` (the `pgdata` volume keeps your data).

---

## Quick self-check (optional)

Test yourself before moving to Lesson 2:

1. How many distinct events are in `shop/7`, `shop/7`, `docs/7`, and `shop/8`?
2. Why must a retry reuse its original `event_id` instead of generating a new one?
3. Why did Step 5c use `count(*) FILTER (WHERE status = 404)` instead of `WHERE status = 404`?
4. Why keep `.env` in `.gitignore`?
5. Does a single `404` response prove an attack?

<details>
<summary>Answers & explanations</summary>

1. **Three** (`shop/7`, `docs/7`, `shop/8`). Only the second `shop/7` repeats both site and ID.
2. A new ID would make PostgreSQL treat the retry as a brand-new request and double-count it.
3. An outer `WHERE status = 404` removes `docs.test` completely; `FILTER` keeps `docs.test` in the output with a count of `0`.
4. `.env` holds your local `POSTGRES_PASSWORD` secret and should never be committed to Git.
5. **No.** A broken link or outdated bookmark can produce a `404` on its own.

</details>

- [ ] I ran `tutorial.sql` twice (`141360` then `0`) and verified event counts in PostgreSQL.
- [ ] I saved my import receipt notes in `practice/lesson-01/import-check.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

When you return after Stage 4 to build the full application importer and observe-only proxy, keep the `tutorial` schema intact and follow these architecture rules:

1. **Application schema (`myautowaf`):** Use SQLAlchemy with the [Psycopg driver](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#module-sqlalchemy.dialects.postgresql.psycopg) and Alembic migrations. Create `zones` and `http_logs` with unique `(zone_id, event_id)` and an index on `(zone_id, ts)`. Store UTC timestamps, method, normalized route, status, duration, synthetic client ID, and optional ASN, JA4, browser family, and verified-bot status (keeping `NULL`/unknown distinct from `false`).
2. **Seeded JSONL importer:** Import JSON Lines in batches, returning `inserted`, `duplicate`, and `invalid` counts. Keep grading labels separate from traffic rows. *(You can start with the repo’s [`scripts/generate_traffic.py`](../scripts/generate_traffic.py).)*
3. **Forwarding vs. allowlist logging:** Bind the observe-only FastAPI proxy to loopback in front of a local toy origin (`/`, `/products/{id}`, `/login`, `/password-reset`). Forward original headers, cookies, queries, and bodies untouched to the origin, while building telemetry strictly from an allowlist (normalized route templates only—never store raw URLs, query strings, bodies, cookies, credentials, or `Authorization` headers).
4. **Simulated metadata (`X-Lab-*`):** Strip `X-Lab-*` headers before forwarding in every mode. Only in an explicitly enabled loopback simulation may `X-Lab-ASN`, `X-Lab-JA4`, and `X-Lab-Verified-Bot` be stored in separate `source=lab` fields; client assertions can never set trusted verified-bot status.
5. **Fail-open observability:** Enqueue sanitized events without blocking origin responses. If PostgreSQL or the detector goes offline, keep forwarding to the origin, retry with the original `(zone_id, event_id)` from a bounded queue, count drops on overflow, and mark affected windows incomplete for baseline and replay.

**Acceptance checks:**
- Re-importing the same file keeps counts fixed and changing grading labels leaves stored events identical.
- Dummy markers in query, body, cookie, and `Authorization` reach the toy origin unchanged and never appear in logs, queues, or PostgreSQL.
- `X-Lab-*` headers never reach the origin and never alter trusted fields.
- Pausing PostgreSQL leaves origin responses working; recovery writes one row per retained event; queue overflow marks affected windows incomplete.

</details>

---

Previous · [0. Stateless vs. stateful WAF](00-stateless-waf.md)  |  [Course overview](../README.md)  |  Next · [2. Learn what normal looks like](02-baselines.md)
