# 5. Review an incident

Moderate · [MyAutoWAF learning project](../README.md)

**Goal** — Turn your Stage 4 replay numbers into a concise, fact-only incident card, trace an append-only review timeline, and verify per-site access control and idempotent alerts.

## Before you start · The big picture

When the guard hands a report to the store manager, it lists only observed numbers ("120 visits, 100 turned away") without guessing why—the door lock might simply be jammed after morning repairs. Every decision (dismiss, reopen) is written in ink on a new line in the ledger, never erased.

**Human-in-the-loop review** separates facts from speculation, enforces per-site read and review permissions on the server, and records every change in an **append-only audit log** with idempotent notifications. Here is how that review flow works inside MyAutoWAF:

![Append-only review and access control animation](../assets/anim-05-review.gif)

```mermaid
flowchart LR
    C["Incident card (counts + history)"] --> A{"Authorized for site?"}
    A -- "Yes" --> D["Decision appended to audit log"]
    A -- "No" --> X["Denied (no site data exposed)"]
```

## What you need

- No new tools required (paper / Markdown exercises + your Stage 4 numbers)
- Save your lab notes in `practice/lesson-05/`

---

## Step 1 · Write a concise, fact-only incident card

A reviewer needs five things in under a minute: **site, time window, observed change (with denominators), uncertainty, and next step**. Avoid vague words like *"traffic exploded"* or unverified causes like *"an attacker broke the shop."*

Compare your draft against this clean model card:

> **Shop (`shop.test`) · January 8, 00:00–00:10 UTC**
> Requests rose from `20` to `120` (`6×` baseline). Of those, `100` returned `404` (`83%`). The narrow `group-x` condition matched `100/100` suspicious requests and `0/20,160` historical requests over 7 complete days. Cause is unknown (a broken release is possible). **Next step:** Check recent release history before acting.

Notice the denominator (`0/20,160`): *"zero historical matches"* is only convincing when the reviewer knows how much complete history was checked.

---

## Step 2 · Trace an append-only decision timeline

Suppose reviewer **Sam** checks the release log at `00:15 UTC`, finds a broken product link, and dismisses the alert—then at `00:25 UTC`, errors continue *after* the link is fixed, so Sam reopens it.

Never overwrite the `00:15` entry or alter the original traffic counts. Append a new row for each action:

| Incident | Reviewer | Time (UTC) | Action | Reason |
| --- | --- | --- | --- | --- |
| `shop-01` | `Sam` | `2026-01-08 00:15` | `dismissed` | Release log confirms broken product link |
| `shop-01` | `Sam` | `2026-01-08 00:25` | `reopened` | Errors continue after link repair |

Every entry records **who, when, what action, and why**, along with the **`rule_version`**, **`evidence_version`**, and **`failed_checks`**. Keep **investigation status** (`open`, `dismissed`, `reopened`) separate from **rule recommendation** (`recommended`, `withheld`) so a strong alert can stay open even when its proposed rule is withheld. If either the rule or the evidence version changes, any earlier approval becomes stale and requires a fresh replay.

---

## Step 3 · Check access control and idempotent notifications

Verify two backend safety rules on paper before building any UI:

1. **Server-side zone & role checks:**
   - A `docs.test`-only reviewer opening a direct URL to `shop-01` must receive `403 Denied` with **zero** shop data leaked.
   - A `shop.test` read-only viewer can read `shop-01`, but `POST /detections/shop-01/reviews` must be denied on the server (hiding a button in React is never enough).
2. **Idempotent notification keys:**
   - Key each delivery by `(zone, incident_id, notification_type, destination)`.
   - Delivering `shop-01` twice (or attaching a second 10-minute window to `shop-01`) produces **1** initial notification per destination. A new incident (`shop-02`) gets its own notification.

---

## Step 4 · Mini-project: save your incident case file

Create `practice/lesson-05/shop-01.md` containing:
1. Your incident card from Step 1 (with counts, denominators, uncertainty, and next step).
2. Your two-row append-only audit log from Step 2 (`00:15 dismissed` and `00:25 reopened`).
3. One access-control test case (authorized read vs. unauthorized `docs.test` request vs. read-only viewer attempting dismissal).
4. One notification-deduplication check (`shop-01`, retry `shop-01`, then `shop-02` to one destination = `2` total notifications).

---

## Quick self-check (optional)

1. Why include the zone and UTC start time on every incident card?
2. Does acknowledging an incident authorize activating a simulated rule?
3. Why is hiding the "Dismiss" button in the frontend insufficient for access control?
4. If a notification receiver saved an alert but its HTTP acknowledgement timed out, how do you prevent displaying it twice on retry?
5. What should the audit log show after one valid dismissal, one duplicate retry of that same submission, and one unauthorized request?

<details>
<summary>Answers & explanations</summary>

1. They let the reviewer locate the exact evidence window and avoid confusing sites or incidents.
2. **No.** Acknowledging receipt and approving an action are separate decisions.
3. Anyone can send an HTTP `POST` directly to the API without using the UI; the server must enforce zone and role permissions on every request.
4. Retry with the same stable delivery key `(zone, incident_id, notification_type, destination)`; the receiver stores that key uniquely and acknowledges repeats without creating a second alert.
5. One dismissal entry (deduplicated by `submission_id`), zero new entries for the retry, and a separate denied-access log event for the unauthorized request without leaking incident data.

</details>

- [ ] I wrote a fact-only incident card with denominators and an append-only two-step audit log.
- [ ] I saved my case file in `practice/lesson-05/shop-01.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

Build the review screen incrementally—start with a read-only view, add review actions and audit logging next, and introduce scheduling last:

1. **API & tables (`users`, `alerts`, `audit_logs`):** Expose `GET /zones`, `GET /detections`, `GET /detections/{id}`, and `POST /detections/{id}/reviews` in FastAPI. Enforce zone access on every endpoint and restrict review mutations to authorized reviewers.
2. **UI (React + Tailwind CSS):** Include a zone selector, pause switch, severity, time range, and review state. On the detail view, show current vs. baseline counts and replay numerators/denominators, plus a review form capturing reviewer, timestamp, and reason for acknowledgement, dismissal, or simulation approval.
3. **Scheduling & notifications:** Start with a scheduler advancing the simulated clock in 10-minute steps using a unique key per `(zone, window, analysis_version)`. Deliver one local notification per incident with a link to the evidence. Add Celery + Redis only when jobs need independent retries or multiple workers; keep decisions and delivery history in PostgreSQL.

**Pass when:** a reviewer can inspect evidence, dismiss a false alarm, view the full audit history, replaying the same window sends no duplicate notification, and approval has no effect on live traffic.

</details>

---

Previous · [4. Replay a proposed rule](04-replay.md)  |  [Course overview](../README.md)  |  Next · [6. Measure whether ranking helps](06-ranking.md)
