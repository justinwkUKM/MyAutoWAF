# 5. Review an incident

Moderate · [MyAutoWAF learning project](../README.md)

**Goal** — Help a reviewer make one decision and preserve the reason. Start on paper before building a screen.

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

## 1. Write the smallest useful incident card

**Key idea** — A reviewer needs enough context to investigate without assuming a cause.

Use your stage 4 results. Cover the example below and draft a few lines containing a site, time, observed change, uncertainty and proposed next step.

> **Shop · January 8, 00:00–00:10 UTC**
> Requests rose from 20 to 120. Of those, 100 returned 404. The narrow condition selected all 100 and none of the previous 20,160 requests. A broken deployment is still possible. Check the release history before acting.

The reviewer needs the denominator. “Zero historical matches” is convincing only when we know the amount and completeness of the history.

**Practice 5.1 · Worked example** — An incident card should separate a measurement from a possible explanation. “Errors rose after a release” reports timing. “The release caused them” needs additional evidence.

1. **Easy** — Rewrite “traffic exploded” using the shop counts and a duration.
2. **Moderate** — Add a sentence that quantifies error impact without claiming a cause.
3. **Challenge** — Write a two-sentence summary for someone who has one minute to decide what to inspect next.

**Knowledge check** — Why include the start time and zone?

<details>
<summary>Hint · 5.1</summary>

Include one comparison, one uncertainty and one action. Use the smallest useful set of numbers.

</details>

<details>
<summary>Solutions and reasoning · 5.1</summary>

1. **Easy** — The shop received 120 requests in ten minutes, up from its usual 20.
2. **Moderate** — 100 of 120 requests returned 404, about 83%. The cause is unknown.
3. **Challenge** — Shop traffic reached six times normal with 100 missing-page responses in ten minutes. The narrow condition matched 0 of 20,160 earlier requests, so check recent release changes before considering it.

**Knowledge check** — They let the reviewer locate the same evidence and avoid confusing sites or incidents.

</details>

- [ ] I can write a concise case summary with a defensible next step.

## 2. Record a decision

**Key idea** — A decision history should preserve the evidence available at each step.

Assume a reviewer finds a faulty product link in a new release. Which action would you record? Write the action, the person, the time and the reason.

A reasonable answer is to dismiss this fixture as benign and record the release evidence. Keep the original counts and the decision as separate records. A later reviewer should be able to see what the detector knew at the time.

**Practice 5.2 · Worked example** — An audit entry records what someone decided at a particular moment. A later correction becomes another entry so readers can reconstruct the timeline.

1. **Easy** — Name four fields needed to record a review besides the incident ID.
2. **Moderate** — Draft an entry for a reviewer who confirmed the broken link at 00:15 UTC.
3. **Challenge** — New evidence at 00:25 calls the dismissal into question. Write the next entry and say which earlier facts change.

**Knowledge check** — Can an acknowledgement authorize a simulated rule?

<details>
<summary>Hint · 5.2</summary>

Imagine the next analyst joining halfway through the investigation. What history would they need?

</details>

<details>
<summary>Solutions and reasoning · 5.2</summary>

1. **Easy** — Reviewer, timestamp, action and reason.
2. **Moderate** — For example, `shop-01 · Sam · 2026-01-08 00:15 UTC · dismissed · release log confirms broken product link`.
3. **Challenge** — Append `shop-01 · Sam · 00:25 UTC · reopened · errors continue after link repair`. Keep the earlier decision and traffic counts intact.

**Knowledge check** — No. Acknowledging receipt and approving an action are separate decisions.

</details>

- [ ] I can reconstruct who changed a decision and why.

## 3. Test a repeated notification

**Key idea** — Retries should have the same visible effect as one successful delivery.

Draw one row for incident `shop-01`. Deliver the same message twice. Now attach a second window to that incident. You should still have one incident, one initial notification and two linked windows. A new incident should receive a new notification.

**Check yourself.** What happens if the reviewer can access only the docs site? Even a direct link to the shop case must reveal no shop data. Check access on the server before returning the record.

**Practice 5.3 · Worked example** — An incident can receive more evidence without needing a second initial alert. For example, retries of one initial alert should reuse the same delivery key.

1. **Easy** — Count initial notifications for the sequence `shop-01`, `shop-01`, `shop-02` to one destination.
2. **Moderate** — Choose a delivery key that supports two destinations and survives retries.
3. **Challenge** — The receiver saved the message but its acknowledgement was lost. Sketch how to avoid displaying it twice.

**Knowledge check** — Does retrying on the sender alone guarantee one visible notification?

<details>
<summary>Hint · 5.3</summary>

Separate the analysis window key from the delivery key. An incident may span several windows.

</details>

<details>
<summary>Solutions and reasoning · 5.3</summary>

1. **Easy** — Two. Each distinct incident needs one initial notification.
2. **Moderate** — Use a stable tuple such as zone, incident ID, notification type and destination. A retry reuses the tuple. A second destination gets its own tuple.
3. **Challenge** — Persist the outgoing message before sending and retry with the same key. Have the receiver store that key uniquely and acknowledge repeats without displaying a second message.

**Knowledge check** — No. A receiver needs a way to recognize a repeated delivery or reconcile it.

</details>

- [ ] I can distinguish new evidence from a new incident and a delivery retry.

## Project assignment · Build the review screen

**Key idea** — Reading a case, changing it and receiving alerts are different permissions.

Begin with one read-only incident view. Add the review action and audit history next. Introduce scheduling only after a manual review works.

1. Create `users`, `alerts` and `audit_logs`. Use FastAPI to expose `GET /zones`, `GET /detections`, `GET /detections/{id}` and `POST /detections/{id}/reviews`. Check zone access on every request. Restrict review actions to authorized reviewers.
2. Build the interface in React with Tailwind CSS. Show a zone selector, a pause switch, severity, time range and review state. On the detail screen, compare current traffic with the baseline and display the rule’s replay counts. Record the reviewer, time and reason for acknowledgement, dismissal or simulation approval.
3. Start with a scheduler that advances the simulated clock by ten minutes. Use a unique key per zone, window and analysis version. Deliver a single local notification per incident with a link to the evidence. Introduce Celery and Redis when jobs need independent retries or multiple workers. Keep decisions and delivery history in PostgreSQL.

**Pass when** a reviewer can explain the finding, dismiss a false alarm and inspect the audit history. Replaying the same window sends no duplicate notification. Approval has no effect on live requests.

**Practice 5.4 · Worked example** — Start with one case and two reviewers. A shop reviewer can open the shop case. A docs-only reviewer should receive no shop details.

1. **Easy** — Sketch a read-only screen with the evidence needed to evaluate a recommendation.
2. **Moderate** — Give a shop viewer read access without review permission. Specify the expected result of opening and then dismissing the case.
3. **Challenge** — Create a manual test using one valid dismissal, one duplicate submission and one unauthorized request. What should the audit log show?

**Knowledge check** — Why is hiding a button insufficient?

<details>
<summary>Hint · 5.4</summary>

Treat permission to view and permission to change as separate checks. Look at the stored rows after each request.

</details>

<details>
<summary>Solutions and reasoning · 5.4</summary>

1. **Easy** — Include the site and time, actual and baseline counts, error count, proposed rule or withholding reason, and replay numerators and denominators.
2. **Moderate** — The authorized read succeeds. The review action is denied on the server, and the incident status remains unchanged.
3. **Challenge** — Save one dismissal using a stable submission ID. The retry returns the prior result without another decision. Deny the unauthorized request and record a separate access event without exposing incident data.

**Knowledge check** — A request can arrive without the interface. The server must check the reviewer and zone on every operation.

</details>

- [ ] I can demonstrate separate read, review and notification permissions.

## Mini-project · An incident case file

Save `practice/shop-01.md` with the incident card, evidence reference, two timestamped review decisions, an access check and the result of a repeated notification. A paper sketch or Markdown table is enough for the first pass.

The final review outcome can become a label for a future evaluation. Lesson 6 uses a separate six-incident example so you can check the arithmetic.

**Completion checklist**

- [ ] Ask a second reader, or your future self, to reconstruct the decision without referring to the raw logs.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [4. Replay a proposed rule](04-replay.md)  |  [Course overview](../README.md)  |  Next · [6. Measure whether ranking helps](06-ranking.md)
