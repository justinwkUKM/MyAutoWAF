# 1. Read and store web requests

Easy · [MyAutoWAF learning project](../README.md)

**Goal** — Read a single event, then explain how the database keeps repeat imports from counting it twice.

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

## 1. Read one request before installing anything

**Key idea** — An event ID is meaningful within the site that issued it.

Imagine a visitor opening a product page. The browser asks for a page and the website replies. An **event** records that exchange.

| Site | Event ID | Time in UTC | Status | Group |
| --- | ---: | --- | ---: | --- |
| shop.test | 1 | 2026-01-01 00:00:01 | 200 | regular |

A status of `200` means success. A `404` means the requested page was missing. One missing page can be an ordinary broken link. In this exercise we will count how often that happens. The group is a synthetic label used later for replay.

**Predict.** If the same event arrives twice, how many rows should we save? What if another site also has an event numbered 1?

**Practice 1.1 · Worked example** — One row represents one exchange. A shop request at 09:00 and a second at 09:01 are two events even if they return the same status.

1. **Easy** — Circle the field that tells you whether event 1 succeeded.
2. **Moderate** — Count distinct events in `shop/7`, `shop/7`, `docs/7` and `shop/8`. Here the number is the event ID.
3. **Challenge** — Sketch two events that have the same status and time but must both be retained. Explain how to tell them apart.

**Knowledge check** — Does a single 404 prove abuse?

<details>
<summary>Hint · 1.1</summary>

Think of a ticket number that starts over at every shop. Which two fields identify the ticket?

</details>

<details>
<summary>Solutions and reasoning · 1.1</summary>

1. **Easy** — Status 200 records a successful response.
2. **Moderate** — There are three. Only the second `shop/7` repeats a site and an ID.
3. **Challenge** — For example, `shop/8` and `shop/9` both returned 200 at 09:02. Different IDs preserve the two exchanges.

**Knowledge check** — No. An outdated bookmark can also produce a missing-page response.

</details>

- [ ] I can identify an event without using its status or time as its ID.

## 2. Prepare your workspace

**Key idea** — Project dependencies and local secrets have different lifetimes from source code.

Use Python 3.12 or later, a running Docker engine with Docker Compose, and OpenSSL. Docker runs PostgreSQL locally. A Python virtual environment keeps this project's packages separate from your other projects. Port 55432 should be free.

Open a terminal (macOS, Linux or WSL) in the MyAutoWAF repository, in the folder containing the README and the `lessons` directory. If you cloned it under Documents, run `cd ~/Documents/MyAutoWAF`. Otherwise, use your actual clone location. Run all eight lessons from this folder and save each named file alongside the README.

**How to read the examples** — Copy each shell block as a whole, including the line containing only `PY` or `SQL` when present. Those lines tell the shell where a small program ends. When a step says “Save as”, put that block in a plain text file with the exact name shown.

The repository’s `.gitignore` already excludes `.venv/`, `.env` and `__pycache__/`. The last command creates a random local password for a new lab. If you already have a `.env` file, add `POSTGRES_PASSWORD` only if it is missing. Keep the same password when reconnecting to an existing database volume.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install "psycopg[binary]>=3.2,<4" pytest
test -e .env || (umask 077 && openssl rand -hex 24 | sed 's/^/POSTGRES_PASSWORD=/' > .env)
```

**Practice 1.2 · Worked example** — A virtual environment selects which Python runs your code. For instance, activating this one should put `.venv/bin` on your command search path.

1. **Easy** — Run `python --version` after activation. Check it against the minimum version.
2. **Moderate** — Run `python -c 'import sys; print(sys.prefix)'` and check the last folder in the result.
3. **Challenge** — Run `git check-ignore -v .env .venv/ __pycache__/` to see which rules match, then run the same command on `README.md`. Predict both results first.

**Knowledge check** — Why keep `.env` out of version control?

<details>
<summary>Hint · 1.2</summary>

Use `pwd` to check the folder and `git check-ignore -v` to see which `.gitignore` line matches each path. Leave your password file closed.

</details>

<details>
<summary>Solutions and reasoning · 1.2</summary>

1. **Easy** — The version should be 3.12 or newer. If it is older, select a supported interpreter before creating the environment.
2. **Moderate** — The path ends in the project’s `.venv`. A system path usually means you skipped activation.
3. **Challenge** — `.env`, `.venv/` and `__pycache__/` each print their matching line in `.gitignore`. `README.md` prints nothing because it is not ignored.

**Knowledge check** — It contains a local secret. Ignoring the file prevents accidental inclusion as a new file. Already tracked files need separate handling.

</details>

- [ ] I can confirm the interpreter path and verify that local secrets and caches are ignored.

## 3. Start PostgreSQL

**Key idea** — The same database is reached differently from the host and from inside its container.

Save as `compose.yaml`. The port is bound to the local machine. The `lab` account owns the disposable tutorial database. Use a separate, restricted application role when you build the API.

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

Start the database and check the connection. [Docker Compose’s wait option](https://docs.docker.com/reference/cli/docker/compose/up/) waits for the configured health check.

```bash
docker compose up -d --wait db
docker compose exec -T db psql -U lab -d myautowaf -c 'SELECT current_database(), current_user;'
```

Expect `myautowaf` and `lab`. If startup fails, check `docker compose logs db`. If port 55432 is busy, change the host port in both `compose.yaml` and `demo.py`.

**Practice 1.3 · Worked example** — The port mapping has a host side and a container side. Your machine uses 55432 to reach PostgreSQL on 5432 inside the container.

1. **Easy** — Run `docker compose ps db`. Find the host address and published port.
2. **Moderate** — Use the connection check above with `SELECT current_database(), 2 + 3 AS result;`. Predict the two values.
3. **Challenge** — On paper, move the host port to 55433. List what changes in Compose, the later Python client and the in-container SQL check.

**Knowledge check** — Does a healthy database guarantee the events table exists?

<details>
<summary>Hint · 1.3</summary>

Ask where each client runs. The host and the container have separate port numbers.

</details>

<details>
<summary>Solutions and reasoning · 1.3</summary>

1. **Easy** — The mapping starts with `127.0.0.1:55432`. That address is the local machine.
2. **Moderate** — Expect `myautowaf` and `5`. A successful query checks more than a running container.
3. **Challenge** — Change the mapping to `127.0.0.1:55433:5432` and Python to port 55433. The SQL check runs inside the container and stays the same.

**Knowledge check** — No. The health check tests database readiness. The SQL setup creates the table later.

</details>

- [ ] I can trace a connection from your machine to the correct database.

## 4. Save a week of practice events

**Key idea** — A repeatable import needs a stable identity for every event.

A **table** stores rows. The primary key, `(zone, event_id)`, identifies a row using two values together. Find that line in the SQL. Then find `ON CONFLICT` at the end, which skips duplicates. The generator creates the rows for you. You can revisit how it works later.

Save as `tutorial.sql`. There are 1,008 ten-minute windows in seven days. Window 1,009 is the observation period. The shop jumps from 20 requests to 120, including 100 missing-page responses. The docs site stays at 120 successful requests. No requests leave your computer.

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

Run this command twice. The `<` sends the SQL file to PostgreSQL.

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < tutorial.sql
```

The first run should show `INSERT 0 141360`. The second should show `INSERT 0 0`. Notices about existing tables are expected.

**Practice 1.4 · Worked example** — The generator numbers windows from zero. In window 2, request 5 gets ID `2 × 1000 + 5 = 2005`.

1. **Easy** — Calculate the ID for request 12 of window 3.
2. **Moderate** — Reconstruct the first import count using 1,008 earlier windows and one final window.
3. **Challenge** — Suppose one zone generated 1,001 events in window 0. Find a conflicting ID in window 1 and propose a safer ID scheme.

**Knowledge check** — Why must a retry reuse the original ID?

<details>
<summary>Hint · 1.4</summary>

Write out the first two IDs of the next window. A skipped row can mean a collision as well as a retry.

</details>

<details>
<summary>Solutions and reasoning · 1.4</summary>

1. **Easy** — `3012`. The number before the last three digits identifies the window in this fixture.
2. **Moderate** — `1008 × (20 + 120) + 120 + 120 = 141360` rows.
3. **Challenge** — Window 0 request 1001 and window 1 request 1 both yield 1001. Use a stable source event ID or keep the zone, window and sequence as separate key fields.

**Knowledge check** — A new ID would make the database treat the retry as another request.

</details>

- [ ] I can explain both the first import count and the empty second import.

## 5. Find event 1

**Key idea** — A query should preserve the population you want to measure.

Read the query from the middle out. `FROM` picks the table, `WHERE` chooses rows, `SELECT` lists the columns to display and `ORDER BY` sorts the result. Try reading it aloud as “Show me event 1 for each site.”

```bash
docker compose exec -T db psql -U lab -d myautowaf <<'SQL'
SELECT zone, event_id, ts, status, cohort
FROM tutorial.events
WHERE event_id = 1
ORDER BY zone;
SQL
```

Expect two rows, one each for `docs.test` and `shop.test`. Both have status 200. The same ID is valid on two different sites. Importing a second copy for the same site adds nothing.

**Try it.** Change the filter to `WHERE event_id = 21`. The shop normally has 20 requests per window. Predict which site will appear, then run the query. Only the docs site should appear.

**Practice 1.5 · Worked example** — A filter narrows the rows you inspect. For example, `WHERE zone = 'shop.test' AND event_id = 1` should return one row. Run the exercises by editing the SELECT statement inside the shell block above.

1. **Easy** — Find the status of shop event 20.
2. **Moderate** — Find event 1008021 on both sites. Compare status and group.
3. **Challenge** — Replace the whole query with one that counts missing pages by site, including sites with zero missing pages.

**Knowledge check** — Why does sorting by site help the comparison?

<details>
<summary>Hint · 1.5</summary>

Filter inside the count if you want to retain sites without matches. An outer WHERE would remove their rows first.

</details>

<details>
<summary>Solutions and reasoning · 1.5</summary>

1. **Easy** — Use `WHERE zone = 'shop.test' AND event_id = 20`. The result is 200.
2. **Moderate** — Use `WHERE event_id = 1008021`. Docs returns `200, regular`. The shop returns `404, group-x`.
3. **Challenge** — `SELECT zone, count(*) FILTER (WHERE status = 404) AS missing FROM tutorial.events GROUP BY zone ORDER BY zone;` returns 0 for docs and 100 for the shop.

**Knowledge check** — It makes the output order predictable. It does not change the counts.

</details>

- [ ] I can write a query that keeps a zero count visible.

**Good stopping point.** Once you can explain why event 1 returned two rows, pause here or continue with the design exercises. To pause the lab, run `docker compose stop db`. Resume with `docker compose up -d --wait db`. The named volume keeps the history.

## Project design · Build an importer, then a local observer

**Key idea** — An import receipt must account for every submitted row, including rejected ones.

On the first pass, do the paper exercises and save the mini-project below. Return to implement the application after stage 4. Keep the tutorial dataset intact. First implement steps 1–3 and verify duplicate handling. Add the proxy only after the importer works. A reverse proxy sits between a visitor and the application that answers the request, called the origin.

1. Keep the `tutorial` schema for the example. Create a separate `myautowaf` schema for the application. Set up SQLAlchemy with the [Psycopg driver](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#module-sqlalchemy.dialects.postgresql.psycopg) and use Alembic to version schema changes. Load credentials from the environment.
2. Create `zones` and `http_logs`. Give each protected site a zone ID. Make `(zone_id, event_id)` unique and index `(zone_id, ts)`. Store UTC timestamps, method, normalized route, status, duration and a synthetic client ID. Add optional network number (ASN), TLS fingerprint (JA4), browser family and verified-bot status. Keep missing values distinct from known values.
3. Build a seeded generator for two fictional sites with seven normal days and an eighth day of labeled incidents. Include a promotion, a broken deployment and a known crawler. Import JSON Lines in batches, count duplicates and report invalid rows. Keep grading labels separate. Exclude bodies, credentials, cookies, raw query strings and authorization headers. *(To jump straight into building the importer, you can start with the repo’s [`scripts/generate_traffic.py`](../scripts/generate_traffic.py).)*
4. Bind the observe-only FastAPI proxy to loopback and configure a fixed local toy origin. Give the origin routes for `/`, `/products/{id}`, `/login` and `/password-reset`. Have missing admin and backup routes return `404`.

**Practice 1.6 · Worked example** — Treat import results like a receipt. If three rows contain two unique events and one retry, a useful receipt says “2 inserted, 1 duplicate, 0 invalid.”

1. **Easy** — Write three sample event records with one repeated site and ID.
2. **Moderate** — Add one record with no site. Predict the receipt for the first and second import into an initially empty application table.
3. **Challenge** — Design a check that changing a grading label cannot change a stored traffic row.

**Knowledge check** — Why keep the tutorial schema separate?

<details>
<summary>Hint · 1.6</summary>

Validate a row before checking its key. A missing site is a data problem even on a retry.

</details>

<details>
<summary>Solutions and reasoning · 1.6</summary>

1. **Easy** — One valid set is `(shop,1,200)`, `(docs,1,200)`, `(shop,1,200)` using site, ID and status.
2. **Moderate** — First run has 2 inserted, 1 duplicate and 1 invalid. The second has 0 inserted, 3 duplicates and 1 invalid.
3. **Challenge** — Import into two clean test datasets with identical events and different answer keys. Compare the sorted normalized rows without ingestion timestamps. Both sets must match.

**Knowledge check** — You can rebuild application tables without changing the examples used to check your work.

</details>

- [ ] I can account for every input row as inserted, duplicate or invalid.

### Forwarding and logging

**Key idea** — Forwarding and observation serve different purposes and need different fields.

Forward the original method, path, query string, body, cookies and authorization to the configured origin. Preserve the origin's response status and body. Build a separate event from an allowlist of fields in step 2. Use route templates such as `/products/{id}` and a fixed label for unmatched paths. Exclude raw URLs, query strings, bodies, cookies, credentials and authorization headers from the event, retry queue, access logs and error messages.

**Practice 1.7 · Worked example** — Make two columns on paper for the origin and the event log. A toy request for `/products/42?colour=blue` reaches the origin with its query. The log stores `/products/{id}`.

1. **Easy** — Place the response status and a dummy session cookie in the correct columns.
2. **Moderate** — Write a safe row for a toy `GET /products/17?ref=demo` that returned 200. Include the method, route and status.
3. **Challenge** — Plan a test with a unique dummy marker in each sensitive field. Where should you look for unintended copies?

**Knowledge check** — Should redaction change what the toy origin receives?

<details>
<summary>Hint · 1.7</summary>

Follow the two copies of the request separately. Consider what gets stored during a failure.

</details>

<details>
<summary>Solutions and reasoning · 1.7</summary>

1. **Easy** — The status can appear in telemetry and on the response. The incoming cookie goes to the origin only.
2. **Moderate** — `GET`, `/products/{id}`, `200`. Neither 17 nor the raw query belongs in this route field.
3. **Challenge** — Verify the markers at the toy origin. Check the event, retry queue, database, access log and error log for absence, including on a failed write.

**Knowledge check** — No. Apply the allowlist while constructing telemetry and preserve application request semantics.

</details>

- [ ] I can separate forwarding checks from redaction checks.

### Simulated metadata

**Key idea** — A value’s source determines which decisions may rely on it.

Ignore `X-Lab-*` headers by default and remove them before forwarding in every mode. Only an explicitly enabled, loopback-only simulation may read `X-Lab-ASN`, `X-Lab-JA4` and `X-Lab-Verified-Bot`. Validate their values, store them in separate simulation fields and mark their source as `lab`. Use them only in isolated fixture runs. A client assertion can never set trusted verified-bot status, grant an exemption or change a live decision. Leave trusted values unknown without a trusted source.

**Practice 1.8 · Worked example** — A lab flag describes a fictional visitor. For example, a simulated bot value can be true while the trusted bot status remains unknown.

1. **Easy** — With simulation off, record the expected result of receiving a lab header.
2. **Moderate** — Sketch the stored fields for an explicitly enabled loopback simulation of a verified bot.
3. **Challenge** — Write a test for an invalid simulated boolean and a second test for a valid one. What must stay identical?

**Knowledge check** — Why is unknown different from false?

<details>
<summary>Hint · 1.8</summary>

Keep the simulated, trusted and missing states distinct.

</details>

<details>
<summary>Solutions and reasoning · 1.8</summary>

1. **Easy** — Ignore and remove it. No simulated value is saved or forwarded.
2. **Moderate** — Record `source=lab` and `simulated_verified_bot=true`. The trusted field remains unknown without independent verification.
3. **Challenge** — The invalid value is rejected as metadata and the valid value stays in simulation fields. Neither changes origin headers, trusted status, forwarding or exemptions.

**Knowledge check** — Unknown means no reliable observation was available. False means a trusted check returned a negative result.

</details>

- [ ] I can trace where a metadata value came from before using it.

### When a dependency fails

**Key idea** — A successful response and a successfully stored event are separate outcomes.

Assign an event ID once and enqueue the sanitized event without waiting for a database write or a detection result. If PostgreSQL, the detector or an optional Redis worker goes offline, keep forwarding to the origin. Retry pending writes from a bounded queue with backoff, reusing the original `(zone_id, event_id)`. On overflow or retry exhaustion, count dropped events and mark affected windows incomplete for baseline and rule replay. Expose queue depth, failed writes and drops locally even during a database outage. Report origin failures separately.

**Practice 1.9 · Worked example** — A bounded queue can fill. With room for two events and three arrivals during an outage, the observer can retain two and must account for one loss.

1. **Easy** — A queue holds four events and already has three. Two more arrive with no writes. Count newly retained and dropped events.
2. **Moderate** — A write succeeds but its acknowledgement is lost. Predict the stored row count after retrying the same key.
3. **Challenge** — Draw a timeline for an outage spanning two windows, with a dropped event in each. Decide which windows can support a rule after recovery.

**Knowledge check** — Should an unavailable detector change the origin response?

<details>
<summary>Hint · 1.9</summary>

Distinguish a delayed event from a lost one. Check the time of the event as well as the time of the retry.

</details>

<details>
<summary>Solutions and reasoning · 1.9</summary>

1. **Easy** — One new event fits. One is dropped. Queue depth is four.
2. **Moderate** — One row. The unique key prevents the retry from inserting a second copy.
3. **Challenge** — Mark both incomplete and withhold any recommendation whose required history includes either gap. Replaying retained rows alone cannot replace dropped events.

**Knowledge check** — No. Forwarding continues. Record the telemetry problem separately from origin availability.

</details>

- [ ] I can explain why an empty queue after recovery does not prove the history is complete.

**Observer acceptance checks** — Run these after implementing the importer and proxy.

- Import the same file twice. Counts stay fixed within each zone, and changing grading labels leaves analytics unchanged.
- Send a toy request with distinct dummy values in the query, body, cookie and authorization header. Verify the origin receives them and returns the same result as a direct request. Verify none appear in logs, queued events or PostgreSQL.
- Repeat a request with lab headers in both modes. Only the simulation records lab values. The origin receives no lab headers, and trusted status stays unchanged.
- Pause each dependency in turn. Check that origin responses still arrive, retries produce one row per retained event after recovery, and forcing queue overflow makes the loss visible and prevents a rule recommendation for the incomplete period.

## Mini-project · A repeatable import receipt

Create a `practice/` folder (`mkdir -p practice`). Use the three example rows from exercise 1.6 and the row with no site. Put one JSON object per line in `practice/events.jsonl`, using `{"zone":"shop","event_id":1,"status":200}` as the pattern. Omit `zone` on the invalid row. Save the two import receipts in `practice/import-check.md`. Use fictional values only. Include a short field list showing what the observer may store. On the first pass, write the expected receipts by hand. These minimal examples test identity only. Add the remaining required fields before testing the full importer. When you build the importer, replace them with measured results.

Use the valid events to explain which counts belong in each site’s history in lesson 2.

**Completion checklist**

- [ ] Verify the receipt balances on both runs and explain why the duplicate cannot raise a traffic count.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [0. Stateless vs. stateful WAF](00-stateless-waf.md)  |  [Course overview](../README.md)  |  Next · [2. Learn what normal looks like](02-baselines.md)
