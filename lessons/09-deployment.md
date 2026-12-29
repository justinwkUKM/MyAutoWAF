# 9A. Local deployment

Moderate · optional deployment lab · [MyAutoWAF learning project](../README.md)

**Goal** — Put a working reverse proxy in front of the corner shop. Watch one rule act immediately and another wait for evidence. Use Docker Compose to connect a second demo of your own.

## Before you start · The big picture

Imagine a shop with a guard at the front door. A red sticker on a parcel is enough for the guard to flag it immediately. Asking for an item that’s out of stock seems ordinary. After fifteen such questions in ten seconds, the guard checks the logbook and briefly pauses that one kind of enquiry. Customers can still look at the shelves.

The **reverse proxy** is the front door. The **origin** is the shop behind it. A stateless rule reads the current request. A stateful rule remembers the shop’s answers in PostgreSQL. The browser uses the same address for the page and every button.

![The same shop in alert and enforce modes. A marker matches immediately, repeated missing stock checks trigger a temporary block, and the product stays available.](../assets/anim-09-deployment.gif)

```mermaid
flowchart LR
    B["Browser · 127.0.0.1:18080"] --> S{"1 · Test marker?"}
    S --> H{"2 · Temporary rule active for this path?"}
    H --> O["Private shop · origin:8001"]
    O -->|"Stock responses only"| P[("PostgreSQL")]
    P -->|"Recent counts and expiry"| H
    S -->|"Match in enforce mode"| X["403 · WAF"]
    H -->|"Match in enforce mode"| X
```

**Lab boundary** — The eight core stages stay offline or observe-only. This separate deployment uses a harmless test marker, two stock fixtures and a fixed teaching baseline. It never imports your earlier rules or claims that the seven-day replay checks passed. Use fictional traffic in a dedicated lab.

## What you need

- Docker with Compose v2 or later, a browser and a terminal. Run the commands in Bash or Zsh. The first build needs internet access.
- OpenSSL for a local password. This lesson runs entirely on your computer.
- Start at the repository root. Save your notes in `practice/lesson-09/`.

## Step 1 · Give the shop one entrance

The [Compose file](../deployment/compose.yaml) starts [the shop](../deployment/demo_site.py), [the proxy](../deployment/waf_proxy.py) and a separate PostgreSQL 17 database. Only the proxy publishes a loopback port. Your Lesson 1 database is untouched.

```bash
mkdir -p practice/lesson-09
cd deployment
test -e .env || (umask 077; printf 'LAB_DB_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env)
docker compose up -d --build --wait
docker compose ps
```

Expect three healthy services. Only `waf` should have a host mapping, `127.0.0.1:18080->8080`. If the port is busy, add `WAF_PORT=18081` to `deployment/.env`, rerun Compose and substitute that port below. Keep this file private and reuse it with the same database volume.

Open [the corner shop](http://127.0.0.1:18080). The first row should show **product · 200 · pass**. Click **Send test marker**. Expect **marker · 200 · stateless**. The guard noticed the sticker and still delivered the parcel.

```bash
curl -i 'http://127.0.0.1:18080/products/42?waf_test=flag'
```

Find `X-WAF-Mode: alert`, `X-WAF-Decision: stateless` and the shop’s JSON. Click **Run 16 missing stock checks**. The shop returns sixteen `404` responses. The decision changes to `review` at check 15. The log numbers all requests, including the initial product lookup.

**Try it** — Change `flag` to `plain`. Predict which response header will change before running the command.

## Step 2 · Enforce just the stateless rule

Keep your terminal in `deployment/`. Run this command and reload the shop.

```bash
WAF_MODE=enforce WAF_LAYERS=stateless docker compose up -d --wait
```

1. Click **View product**. Expect `200 · pass`.
2. Click **Send test marker**. Expect `403 · stateless` on the very first request. The WAF answered before the shop saw the request.
3. Run the 16 checks again. Every response stays `404 · pass`. This layer has no stock history to consult.

**Try it** — Click **Missing stock** once more. Why doesn’t the seventeenth request change the decision?

## Step 3 · Add the PostgreSQL logbook

```bash
WAF_MODE=enforce WAF_LAYERS=both docker compose up -d --wait
docker compose exec waf python history.py reset
```

Reload the page. Start one burst with **Run 16 missing stock checks**. The [window calculation](../deployment/history.py) counts completed `GET /demo/available` and `GET /demo/missing` responses together over the last ten seconds. The practice baseline is five stock checks. The detector needs **at least 15 responses** (3 × 5) **and at least half errors** (HTTP 400 or higher).

| Stock check | HTTP | Decision | What happened |
| --- | --- | --- | --- |
| 1–14 | 404 | `pass` | The shop answered. Volume is still below 15. |
| 15 | 404 | `review` | This answer supplies the evidence. A 20-second timer starts. |
| 16 | 403 | `stateful` | The WAF stops the next missing-stock check. |
| View product during the hold | 200 | `pass` | The temporary rule covers only `GET /demo/missing`. |

Click **View product** and **Available stock** while the rule is active. Both should work. After 20 seconds, click **Missing stock** again. Expect `404 · pass`. Blocked requests never extend the timer. All learners using this deployment share the same shop window.

**Try it** — After a reset, make eight available checks and seven missing checks within ten seconds. Why is the fifteenth decision still `pass`? Add one more missing check to reach exactly 50% errors. The automated check below repeats this exercise if clicking takes too long.

## Step 4 · Check the evidence and stop the rule

Run another burst from a fresh window. Look at the control row before the timer expires.

```bash
docker compose exec waf python history.py reset
for i in $(seq 1 16); do
  curl -sS -o /dev/null -w "%{http_code} " http://127.0.0.1:18080/demo/missing
done
echo
docker compose exec db psql -U lab -d demo -c \
  'SELECT stopped, blocked_until, clock_timestamp() < blocked_until AS active FROM control;'
```

Expect fifteen `404` responses, then `403` and `active = t`. The [database schema](../deployment/init.sql) stores response time, mode and status for the stock window. Old samples are pruned on the next eligible observation. This table is separate from the course’s historical audit data.

```bash
docker compose exec waf python history.py stop
docker compose restart waf
WAF_MODE=enforce WAF_LAYERS=both docker compose up -d --wait
curl -i 'http://127.0.0.1:18080/products/42?waf_test=flag'
```

Expect `200` and `X-WAF-Decision: stopped` even after the restart. The stop command clears the hold and pauses both layers. It is only available to the operator. Restore alert mode and resume from an empty window.

```bash
docker compose up -d --wait
docker compose exec waf python history.py reset
```

**Troubleshooting** — `degraded` means PostgreSQL was unavailable. This lab forwards traffic in that case, so a `200` alone cannot prove protection. Check `docker compose ps` and `docker compose logs --tail=30 waf db`. A `502` indicates that the proxy couldn’t reach the origin. If you see no `X-WAF-Decision` header, check the browser address.

**Shadow policy check (optional — used in Lesson 11)** — Test a candidate policy without changing enforcement, timers, or window counts by setting `WAF_SHADOW_RULE=missing_stock`:

```bash
WAF_MODE=enforce WAF_LAYERS=both WAF_SHADOW_RULE=missing_stock docker compose up -d --wait
docker compose exec waf python history.py reset
curl -i http://127.0.0.1:18080/demo/missing
```

Expect `HTTP 404`, `X-WAF-Decision: pass`, `X-WAF-Total: 1`, and a separate `X-WAF-Shadow: would-block:missing_stock` header. Origin responses, active timers, and enforcement counts stay identical with shadow mode on or off. Clear it with `WAF_SHADOW_RULE= docker compose up -d --wait`.

## Step 5 · Connect another demo website

The included [shop page](../deployment/shop.html) uses relative URLs such as `/products/42`. The browser never needs the origin address. For another trusted Dockerized demo (for example, the standalone [Forma storefront](../storefront/README.md) included in `storefront/`), keep the WAF as the only entry point.

1. In `compose.yaml`, replace the `origin` service’s `build` and `command` with your app’s build context and launch command. Keep `networks: [shop]` and no `ports` entry. Have the app listen on `0.0.0.0` inside its container.
2. If it listens on `3000`, change the origin health check to a command available in your image that checks port `3000`. Set `ORIGIN_URL=http://origin:3000` in `deployment/.env`. Keep the WAF health check pointed at its own port. Both checks expect a successful home page.
3. Use relative links and API calls. If your app needs a public base URL, set it to `http://127.0.0.1:18080`. Remove any direct host mapping to the app. A separate published origin port lets visitors bypass the guard.
4. Run `docker compose up -d --build --wait`, reset the window and check your home page with `curl -i http://127.0.0.1:18080/`. Expect your content and `X-WAF-Mode: alert`. Try `/?waf_test=flag` to confirm the stateless decision.
5. To repeat the stateful exercise, implement the two stock routes with the same `200` and `404` responses. The proxy deliberately ignores unrelated routes. Restore the included Compose settings after the exercise.

**Try it** — Trace one button click from browser to proxy to origin and back. Which address should appear in the browser’s Network panel?

## Step 6 · Save your deployment log and shut down

Create `practice/lesson-09/deployment-check.md` with a row for each mode. Record the marker status, checks 15 and 16, the product status during the hold, and the result after stop and restart. Explain why the two `403` responses have different causes. Leave credentials and project identifiers out of the log.

```bash
docker compose down
cd ..
# Optional end-to-end test in a separate, disposable Compose project
python3 tests/check_deployment.py
```

The first command retains the demo database. The test starts its own stack, checks the three configurations, restart, expiry and database outage, then removes only its own resources.

## Quick self-check

1. Why does the fifteenth missing check still reach the shop?
2. What happens if all 15 checks succeed?
3. Why does a restart preserve the stop switch?
4. Why would publishing the shop’s own port weaken the deployment?

<details>
<summary>Answers and explanations</summary>

1. The detector needs the fifteenth origin response before it can decide.
2. Volume passes the first test, but zero errors fails the second.
3. PostgreSQL stores the control row independently of the proxy process.
4. A browser could use that port to skip both checks.

</details>

- [ ] I can distinguish a shop response from either kind of WAF block.
- [ ] I verified expiry, stop and recovery and saved the results.
- [ ] I shut down resources I no longer need.

<details>
<summary>Second-pass build spec · before protecting real users</summary>

This lab buffers small requests and responses, opens a database connection for each gate check and shares one control row. Its marker is a teaching aid. Add bounded streaming, connection pooling, per-site isolation, a reviewed failure policy and operational monitoring before considering real traffic. Keep automatic enforcement disabled while gathering complete history. Apply the Lesson 4 replay gates, human approval, durable audit history and rollback checks from Lessons 5 and 8. Test these under load and rehearse recovery before exposing a public endpoint.

</details>

---

Optional local extension · [Add a threat-intelligence feed](09a-threat-intelligence.md)

Previous · [8. Simulate a temporary rule](08-simulation.md)  |  [Course overview](../README.md)  |  Next · [9B. Independent cloud deployment](09b-independent-cloud.md)
