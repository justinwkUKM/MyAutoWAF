# 10. Connect incidents across time

Advanced · optional local track · [MyAutoWAF learning project](../README.md)

**Goal** — Keep the 30-minute (3-window) incident cap intact while linking related incidents in the same zone using expiring, corroborated evidence links, modeled in Python JSON and optionally verified across a real PostgreSQL restart.

## Before you start · The big picture

The corner shop’s security desk caps every incident folder at 30 minutes so no single file grows forever. When a noisy 40-minute disruption spills into a second folder, the guard paper-clips a dated **cross-reference note** between Folder 1 and Folder 2 listing the shared clues—and sets an expiry date on the clip so old guesses never linger. A shared jacket color alone (one fingerprint) is never enough to staple two folders together.

In a full deployment, **cross-incident links** preserve original incident boundaries while recording an explainable, expiring relationship (`incident_links`) in PostgreSQL—requiring the same zone, corroboration beyond a shared fingerprint, and survival across restarts. In this lesson you first run a **Python JSON persistence model**, then optionally verify real PostgreSQL restart persistence using the Lesson 9A stack.

```mermaid
flowchart LR
    I1["Incident 1 (10:00–10:30)"] --> C{"Same zone + corroborated + unexpired?"}
    I2["Incident 2 (10:30–10:40)"] --> C
    C -- "Yes" --> L["Expiring link (JSON model · optional PostgreSQL check)"]
    C -- "No" --> N["Keep separate (no active link)"]
```

## What you need

- Python 3 (standard library only — no cloud account needed)
- Save your lab notes in `practice/lesson-10/`

---

![The fourth window starts a second incident. Corroboration creates a temporary link.](../assets/anim-10-links.svg)

## Step 1 · Predict the link cases

In `scripts/generate_traffic.py`, the `route_scan` scenario runs across **four consecutive 10-minute windows** (`10:00`, `10:10`, `10:20`, `10:30` UTC) on `shop.test` with a mid-campaign JA4 pivot. Under Lesson 3’s 3-window cap, it splits into **two incidents**: `inc-1` (`10:00–10:30`) and `inc-2` (`10:30–10:40`).

Before running the code, predict whether an active link should exist in each of these six cases:
1. Same zone (`shop.test`), corroborated (`≥ 2` shared anomalous routes + same dominant `4xx` class), checked before expiry.
2. Same link reloaded **after a process restart** (still before expiry).
3. Same clues, but `inc-2` is on a **different zone** (`docs.test`).
4. Same zone, **only a shared JA4 fingerprint** (zero corroborated route/error overlap).
5. Valid link checked **at its expiry timestamp**.
6. The same record queried **one second before creation**.

---

## Step 2 · Run the JSON persistence model in Python

This Python exercise is a **persistence model**: it simulates a restart by serializing the link to JSON and loading it back. To verify **actual database restart persistence**, run the optional PostgreSQL check below against your Lesson 9A stack.

```bash
python3 - <<'PY'
import json
from datetime import datetime, timedelta, timezone

def make_link(a, b, *, now, ttl_hours=6):
    if a["zone"] != b["zone"] or a["id"] == b["id"]:
        return None
    shared_routes = (set(a["anomalous_routes"]) & set(b["anomalous_routes"])) - {"/unmatched"}
    same_err = a["dominant_error"] is not None and a["dominant_error"] == b["dominant_error"]
    # Corroboration required beyond a shared fingerprint alone
    if len(shared_routes) < 2 or not same_err:
        return None
    return {
        "from_incident": a["id"],
        "to_incident": b["id"],
        "zone": a["zone"],
        "source": "corroborated_route_error_overlap",
        "supporting_observations": sorted(shared_routes),
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(hours=ttl_hours)).isoformat(),
        "reason": f"{len(shared_routes)} shared anomalous routes + {a['dominant_error']}",
    }

def is_active(link, at_ts):
    return (link is not None and datetime.fromisoformat(link["created_at"])
            <= at_ts < datetime.fromisoformat(link["expires_at"]))

t0 = datetime(2026, 1, 8, 10, 40, tzinfo=timezone.utc)
inc1 = {"id": "inc-1", "zone": "shop.test", "ja4": "fp-a", "anomalous_routes": ["/search", "/products/{id}"], "dominant_error": "4xx"}
inc2 = {"id": "inc-2", "zone": "shop.test", "ja4": "fp-b", "anomalous_routes": ["/search", "/products/{id}"], "dominant_error": "4xx"}

link = make_link(inc1, inc2, now=t0)
persisted = json.loads(json.dumps(link))  # simulate restart reload

print("1. corroborated before expiry:", is_active(link, t0 + timedelta(hours=1)))
print("2. after restart:             ", is_active(persisted, t0 + timedelta(hours=2)))
print("3. different zone:            ", make_link(inc1, {**inc2, "zone": "docs.test"}, now=t0) is not None)
print("4. shared fingerprint only:   ", make_link(inc1, {**inc2, "ja4": "fp-a", "anomalous_routes": []}, now=t0) is not None)
print("5. at expiry:                 ", is_active(persisted, t0 + timedelta(hours=6)))
print("6. before creation:           ", is_active(persisted, t0 - timedelta(seconds=1)))
PY
```

**Expected output** → `True`, `True`, `False`, `False`, `False`, `False`. Both original incident boundaries remain unchanged; only the corroborated same-zone link is active before expiry and survives restart.

---

**Optional PostgreSQL restart check (requires Lesson 9A).** The Python step above models reload with JSON. To verify actual restart persistence in a real database, use only your dedicated [Lesson 9A](09-deployment.md) stack. From the repository root with that stack running, run the following in a subshell. The [SQL exercise](../deployment/incident_links.sql) stores one dated link separately from proxy traffic.

```bash
(
cd deployment || exit 1
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d demo < incident_links.sql
docker compose restart db
docker compose up -d --wait
docker compose exec -T db psql -U lab -d demo -c "SELECT count(*) FROM incident_links WHERE zone='shop.test' AND first_id='inc-1' AND second_id='inc-2';"
)
```

Expect one row after restart, even if you load the same exercise twice.

## Step 3 · Mini-project: save your incident link record

Create `practice/lesson-10/incident-links.md` recording:
1. The two incidents from the 4-window scenario (`inc-1`: 3 windows, `inc-2`: 1 window).
2. The link record (`zone`, `source`, `supporting_observations`, `created_at`, `expires_at`, `reason`).
3. Your observed results for all six checks (corroborated, restart, different zone, fingerprint-only, expired, before creation).

Carry your linked incident pair into Lesson 13’s capstone case file.

---

## Quick self-check (optional)

1. Why add an expiring link instead of simply extending the incident cap from 30 minutes to 24 hours?
2. Why is a shared JA4 fingerprint alone insufficient to link two incidents?
3. What must happen to a valid link after a restart, and after its `expires_at` timestamp passes?

<details>
<summary>Answers & explanations</summary>

1. Keeping the 3-window cap preserves clean, comparable incident boundaries while links capture multi-window campaigns without mutating earlier incidents.
2. Many unrelated clients (such as browsers or shared proxies) can share a TLS fingerprint; linking requires behavioral corroboration.
3. Persisted links survive restarts while `created_at <= now < expires_at`, and become inactive automatically once `expires_at` is reached.

</details>

- [ ] I verified all six link cases (corroborated, restart, different zone, fingerprint-only, expired, before creation).
- [ ] I saved my link record in `practice/lesson-10/incident-links.md`.

---

Previous · [8. Simulate a temporary rule](08-simulation.md)  |  [Course overview](../README.md)  |  Next · [11. Tiered investigation](11-tiered-investigation.md)
