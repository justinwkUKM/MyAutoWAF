# 4. Replay a proposed rule

Moderate · [MyAutoWAF learning project](../README.md)

**Goal** — Decide whether to recommend a rule when two options cover the same unusual activity.

## Before you start · The big picture

Before proposing a restriction, the guard checks how much of today's suspicious activity it would match. Then the guard checks last week's records to see how many earlier requests it would have matched.

**Rule replay** measures coverage and known ordinary matches in the current incident. It separately measures historical matches across seven complete days, including verified bots, before recommending a rule to a human. Here is how MyAutoWAF compares a broad rule against a narrow one:

![7-day historical rule replay animation](../assets/anim-04-replay.gif)

```mermaid
flowchart LR
    R["Candidate rule"] --> C["Current incident: coverage and ordinary matches"]
    R --> H["Seven-day history: matches, bots and completeness"]
    C --> G{"All safety checks pass?"}
    H --> G
    G -- "Pass" --> REC["Recommend for review"]
    G -- "Fail" --> W["Withhold rule (keep alert)"]
```

## 1. Predict the trade-off

**Key idea** — Coverage and impact answer different questions about the same candidate.

If you are starting a new session, open the MyAutoWAF repository root in Terminal and run `docker compose up -d --wait db`. This lesson uses the saved data from stage 1.

From stage 3 you know that 100 of the shop’s 120 recent requests returned errors. The generator marked those 100 as `group-x`. A rule is a condition that selects requests. **Replay** means applying that condition to saved rows without affecting traffic.

Write down two guesses. How many ordinary requests will a site-wide rule select now? How many requests will it select from 1,008 earlier windows of 20 requests each?

**Practice 4.1 · Worked example** — Coverage asks how many suspicious requests a condition catches. If a rule matches 9 of 10 suspicious requests and 4 ordinary ones, its coverage is 90% and its ordinary match count is 4.

1. **Easy** — Of 120 requests, 100 are suspicious. How many are ordinary?
2. **Moderate** — A proposed rule matches 90 suspicious requests and 10 ordinary ones in that window. Calculate suspicious coverage and the fraction of ordinary requests affected.
3. **Challenge** — Compare two rules that match 95 suspicious and 3 ordinary requests versus 90 suspicious and none ordinary. Which would you replay first under a zero-known-benign policy?

**Knowledge check** — Can coverage tell you how many ordinary visitors are affected?

<details>
<summary>Hint · 4.1</summary>

Use a different denominator for each population. Count requests, since the data does not identify unique visitors.

</details>

<details>
<summary>Solutions and reasoning · 4.1</summary>

1. **Easy** — 20. Subtract the suspicious set from the total.
2. **Moderate** — Coverage is 90 ÷ 100 = 90%. Ordinary impact is 10 ÷ 20 = 50%.
3. **Challenge** — Replay the second first. It sacrifices five suspicious matches but passes the current benign check. Historical replay is still required.

**Knowledge check** — No. Coverage describes suspicious requests. Measuring people would require separate visitor data.

</details>

- [ ] I can explain which population each percentage describes.

## 2. Compare the rules

**Key idea** — A rule that deliberately matches nothing is a useful check on the replay query.

Save as `replay.sql`. In this toy dataset, `group-x` identifies the unusual group. Compare matching that group with matching every request in the shop. Both choices cover all 100 suspicious events, so the deciding factor is how many other requests they affect.

```sql
WITH sample AS (
    SELECT ts >= timestamptz '2026-01-08 00:00+00' AS recent,
           cohort = 'group-x' AS suspect
    FROM tutorial.events
    WHERE zone = 'shop.test'
      AND ts >= timestamptz '2026-01-01 00:00+00'
      AND ts <  timestamptz '2026-01-08 00:10+00'
), candidates AS (
    SELECT rule, recent, suspect,
           (rule = 'whole-site' OR suspect) AS hit
    FROM sample CROSS JOIN (VALUES ('group-x'), ('whole-site')) AS r(rule)
)
SELECT rule,
       count(*) FILTER (WHERE recent AND suspect AND hit) AS covered,
       count(*) FILTER (WHERE recent AND NOT suspect AND hit) AS other_now,
       count(*) FILTER (WHERE NOT recent AND hit) AS prior_hits,
       count(*) FILTER (WHERE NOT recent) AS prior_total
FROM candidates GROUP BY rule ORDER BY rule;
```

Run the file against the stage 1 database. Read across each row. The first count is suspicious requests selected now, the second is other requests selected now, and the last two are matches and total requests from the earlier week.

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U lab -d myautowaf < replay.sql
```

```text
rule        covered  other_now  prior_hits  prior_total
group-x         100          0           0        20160
whole-site      100         20       20160        20160
```

**Decision** — Send the narrow condition for review and withhold the site-wide condition. The site-wide rule would also affect 20 ordinary requests now and every historical request. In the full application, derive conditions from observed attributes and use independent labels to grade them.

**Why this example is easy.** The same label defines the suspicious group and the narrow condition. Its perfect coverage is built into the exercise. It teaches counting. To measure detection quality, keep the answer key separate from the fields you use to choose a rule.

**Practice 4.2 · Worked example** — Think of the SQL output as a receipt for each condition. The four counts tell you what it covers now and what it would have selected in the past.

1. **Easy** — Compute the difference in current ordinary matches between the two rows.
2. **Moderate** — Add a third candidate called `none` that never matches. Predict its counts before editing a copy of the query.
3. **Challenge** — Explain why the original narrow rule cannot miss a labeled suspicious request. Sketch a more independent test.

**Knowledge check** — Why is the historical denominator the same for all three rules?

<details>
<summary>Hint · 4.2</summary>

Inspect the expression defining `hit`. What happens to every rule name other than `whole-site` in the original version?

</details>

<details>
<summary>Solutions and reasoning · 4.2</summary>

1. **Easy** — The site-wide rule selects 20 more ordinary requests.
2. **Moderate** — Add `('none')` to VALUES and change the hit expression to `(rule = 'whole-site' OR (rule = 'group-x' AND suspect))`. Expect 0 covered, 0 other now, 0 prior hits and 20,160 prior total.
3. **Challenge** — Both the label and the match use `suspect`. Use a separate answer key keyed by event ID and a matcher that sees only observed fields. Include at least one known incident outside the chosen group and one ordinary event inside it.

**Knowledge check** — All are evaluated against the same shop history, even the rule that never matches.

</details>

- [ ] I can add a negative control and explain why independent grading matters.

## 3. Practice withholding a rule

**Key idea** — A display value can hide a small but important difference near a cutoff.

Imagine the narrow rule had matched three prior requests instead of zero. Calculate `100 × 3 / 20160`. The result is about **0.0149%**. With the lab limit of 0.01%, you would keep the alert and withhold the rule. The threshold is a teaching choice.

**Practice 4.3 · Worked example** — Convert a percentage to a fraction before comparing. A limit of 0.01% means at most one match per 10,000 historical requests.

1. **Easy** — Does 1 historical match out of 20,160 meet that limit?
2. **Moderate** — Find the largest whole number of prior matches allowed out of 20,160.
3. **Challenge** — Decide whether 1 out of 9,999 qualifies. Explain why displaying two decimal places can mislead a reviewer.

**Knowledge check** — What should zero matches in an empty history mean?

<details>
<summary>Hint · 4.3</summary>

Keep full precision until after the decision. Try multiplying both sides by the denominator.

</details>

<details>
<summary>Solutions and reasoning · 4.3</summary>

1. **Easy** — Yes. The rate is about 0.00496%.
2. **Moderate** — Two. The exact allowance is 2.016. Rounding it upward would admit three matches.
3. **Challenge** — It exceeds the limit even though the display rounds to 0.01%. Compare `prior_hits × 10000 <= prior_total` only after verifying a positive denominator and complete history.

**Knowledge check** — Insufficient evidence. Preserve the alert and withhold the recommendation.

</details>

- [ ] I can make a threshold decision before rounding for display.

**Checkpoint.** Explain why both rules can have 100% coverage and very different consequences. You now have a complete local report. To pause the lab, run `docker compose stop db`. Resume with `docker compose up -d --wait db`. The named volume keeps the history.

## Project assignment · Generate conditions and test them

**Key idea** — Each safety condition must hold for the same rule and the same replay period.

For the application build, return to the [stage 1 importer and observer](01-events.md), then complete the stage 2 and 3 assignments in order. For the guided exercises, use the counts below without implementing the full matcher. *(To test multi-attribute replay against realistic `events.jsonl` and separate `labels.jsonl` right away, run [`scripts/generate_traffic.py`](../scripts/generate_traffic.py).)*

1. Build `recommended_rules` from allowed fields only. Scope each condition to one zone and combine method, route, ASN, JA4 or browser family. Exclude individual IP addresses. Store structured conditions and evaluate them using one matcher for both current and historical requests.
2. Save the results in `rule_validations`. Divide suspicious matches by the size of the suspicious group for coverage. Divide earlier matches by all requests in that zone during the seven days immediately before the incident for historical impact. Store counts and percentages. Measure known benign matches in the current window separately.
3. For this lab, require at least 80% coverage, at most 0.01% historical matches, zero verified-bot matches and seven complete days of nonempty history. Reject conditions that match known legitimate users in the current window. If none qualify, retain the incident and record why no rule was recommended.

**Pass when** both outcomes below are reproducible. Treat historical matches as a warning about possible impact. Historical traffic can itself contain abuse.

**Practice 4.4 · Worked example** — A recommendation must pass every gate. For instance, 99% coverage cannot compensate for a known verified-bot match.

1. **Easy** — Check 80 matches from 100 suspicious requests, zero historical matches, complete nonempty history and no ordinary or verified-bot matches.
2. **Moderate** — Change only the history to six complete days. Record the decision and a reason code.
3. **Challenge** — Design a test for a rule missing a required fingerprint field. How should an application avoid silently broadening it?

**Knowledge check** — Why store the counts as well as the percentages?

<details>
<summary>Hint · 4.4</summary>

Think of each condition as a separate version. Record the reason for each rejection.

</details>

<details>
<summary>Solutions and reasoning · 4.4</summary>

1. **Easy** — The condition qualifies for human review. Exactly 80% meets the inclusive coverage threshold.
2. **Moderate** — Withhold the rule with a reason such as `INCOMPLETE_HISTORY`. The incident remains visible.
3. **Challenge** — Treat the condition as unavailable when its required field is missing. A broader alternative must be a distinct candidate with a fresh replay and independent decision.

**Knowledge check** — They let someone reconstruct the decision and distinguish strong evidence from small samples.

</details>

- [ ] I can explain every recommendation or rejection using replay counts.

### Acceptance test with a larger dataset

**Key idea** — Changing one input at a time tells you which safety check changed the decision.

Create a second fixture for `shop.test`. The catalog normally receives 200 requests per ten minutes. The latest window contains 2,000 suspicious requests and 200 ordinary ones. Of the suspicious requests, 1,800 share the same route, method, fingerprint and network. The previous week contains 1,000,000 requests across the site.

- **Recommend for review.** A condition combining route, method, fingerprint and network matches 1,800 of the 2,000 suspicious requests (90%), 4 of 1,000,000 historical requests (0.0004%), no verified bots and none of the 200 ordinary visitors.
- **Withhold the rule.** Remove the fingerprint from the available data. The best remaining condition still matches 90% of the suspicious group, but also matches 2,000 historical requests (0.2%). Show the same incident with a warning that the rule is too broad.

**Deliverable** — Build a replay command that accepts a zone and time range. Its report must show the observed change, evidence, decision, replay counts and any reason for withholding a rule. Running the same input twice must give the same decision.

**Practice 4.5 · Worked example** — Scale changes the cost of a tiny percentage. At a million requests, 0.01% corresponds to 100 historical matches.

1. **Easy** — How many suspicious requests does the 1,800-match rule miss?
2. **Moderate** — At the same coverage, replace the four prior matches with 101. Does the rule pass?
3. **Challenge** — Create a paired test for exactly 100 prior matches. In one run include a verified bot among those matches. In the other, include none. Assume all other gates pass.

**Knowledge check** — Should a failed rule cause the incident to disappear?

<details>
<summary>Hint · 4.5</summary>

Hold the denominator fixed. A separate safety check can change the decision even when the displayed percentages agree.

</details>

<details>
<summary>Solutions and reasoning · 4.5</summary>

1. **Easy** — 200 out of 2,000.
2. **Moderate** — No. 101 out of a million is 0.0101%, just above the limit.
3. **Challenge** — Both have 0.01% historical impact. Only the run without a verified-bot match qualifies. The other must record the failed bot check.

**Knowledge check** — No. The incident records unusual activity. A recommendation is a separate judgment.

</details>

- [ ] I can produce two replay reports with equal coverage and different decisions.

## Mini-project · A rule review report

Keep `replay.sql` and save `practice/replay.md`. Include one row per candidate with coverage, current ordinary matches, historical matches, historical total, decision and reason. Add a third hypothetical row with incomplete history.

Use the two measured rows to draft an incident card in lesson 5.

**Completion checklist**

- [ ] Explain why a rule with full coverage can still be withheld and identify which figures came from the lab.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [3. Decide when to raise an alert](03-detection.md)  |  [Course overview](../README.md)  |  Next · [5. Review an incident](05-review.md)
