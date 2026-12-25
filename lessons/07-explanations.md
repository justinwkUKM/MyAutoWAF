# 7. Check an AI explanation

Advanced · [MyAutoWAF learning project](../README.md)

**Goal** — Decide which claims a reviewer can verify before connecting a language model.

## Before you start · The big picture

Suppose two assistants summarize the logbook for the manager. If they disagree, or if an assistant writes "120 intruders" when the logbook says "100 errors in 120 requests," the manager discards the summary and reads the original logbook directly.

**Grounded AI verification** treats language models as untrusted narrators: outputs must pass strict schema and evidence-ID checks against stored counts, and any mismatch, disagreement, or timeout falls back to a deterministic template. Here is how the two-reviewer gate protects the dashboard:

![Two-reviewer consensus and grounded fallback animation](../assets/anim-07-explanations.gif)

```mermaid
flowchart LR
    E["Stored evidence"] --> V["Two local reviewers"]
    V --> C{"Reviewer decisions"}
    C -- "Both alert" --> CH["Validate explanation and evidence"]
    CH -- "Valid" --> OK["Explanation for review"]
    CH -- "Invalid / timeout" --> FB["Template fallback"]
    C -- "Both benign" --> BEN["Record for evaluation"]
    C -- "Disagreement / abstention / timeout" --> HR["Human review"]
```

## 1. Choose the supported explanation

**Key idea** — Each claim must be supported at the level of detail it asserts.

Read the shop report again. Which sentence could you put in the dashboard?

- **A.** The shop returned 100 errors in 120 requests. The cause is unknown.
- **B.** An automated attacker sent all 120 requests. Blocking the site is safe.

A is supported by the saved counts. B invents a cause and ignores the 20 ordinary requests. Label each claim as observed, inferred or unknown. A reviewer should be able to trace every observed number to a stored record.

**Practice 7.1 · Worked example** — A count is an observation. A theory about who caused it is an inference. For example, “120 requests” is supported here, while “120 different visitors” would require identity evidence.

1. **Easy** — Classify “the shop had six times its normal volume” as measured, inferred or unknown. Show the calculation.
2. **Moderate** — Rewrite “a bot broke the shop” so it contains only supported facts and a possible explanation.
3. **Challenge** — List the evidence needed before claiming that the rule would have affected no ordinary requests outside the sample.

**Knowledge check** — Does zero historical matches guarantee the next visitor will be unaffected?

<details>
<summary>Hint · 7.1</summary>

Ask whether the subject is a request, a person or a cause. The report only counts one of these directly.

</details>

<details>
<summary>Solutions and reasoning · 7.1</summary>

1. **Easy** — It is derived from recorded values. 120 ÷ 20 = 6.
2. **Moderate** — The shop returned 100 missing-page errors in 120 requests. A broken link is one possible cause, which the release history could help verify.
3. **Challenge** — A complete, independently labeled population for the stated period would be needed to make that retrospective claim. There is no evidence here that guarantees future impact. Report the observed sample and limits.

**Knowledge check** — No. Future traffic may differ from the observed period.

</details>

- [ ] I can separate measured values from uncertain interpretations.

## 2. Practice a disagreement

**Key idea** — Agreement, disagreement and insufficient evidence require distinct handling.

Imagine two independent reviews. One reviewer flags the change in traffic. The other suggests a broken release. Write down a next step before checking the answer.

Send the disagreement to a person. Include both explanations and the measured counts. Keep the replayed rule unchanged. Even a unanimous vote does not prove a cause.

**Practice 7.2 · Worked example** — A reviewer may support an alert, judge activity benign or abstain. An abstention means the evidence is insufficient. Handle that uncertainty explicitly.

1. **Easy** — Both reviewers support an alert. What is the next permitted step?
2. **Moderate** — Reviewer A votes benign and reviewer B abstains. Write a one-line handoff.
3. **Challenge** — Make a decision table covering every pair of the three verdicts. Count how many ordered pairs need human review under this policy.

**Knowledge check** — Do two model calls on the same evidence prove independent expertise?

<details>
<summary>Hint · 7.2</summary>

Draw a three-by-three grid. Treat two abstentions as unresolved even though the votes match.

</details>

<details>
<summary>Solutions and reasoning · 7.2</summary>

1. **Easy** — Prepare an explanation using verified evidence and the deterministic replay result. Do not activate a rule.
2. **Moderate** — Human review requested because the evidence is incomplete. Include both verdicts, the relevant counts and the missing information.
3. **Challenge** — Of nine ordered pairs, only two bypass escalation. Two alert votes proceed to explanation, and two benign votes are recorded for evaluation. The six disagreements and the double abstention go to a person.

**Knowledge check** — No. They can share the same bias or missing evidence. Measure their errors against independent labels.

</details>

- [ ] I can handle disagreement and abstention without changing a rule.

## 3. Handle a missing or incorrect answer

**Key idea** — Checking field types and checking their values catch different errors.

This exercise checks two numbers in a structured response. It deliberately leaves prose out so a model cannot change the decision through an unsupported sentence.

```bash
python3 - <<'PY'
evidence = {"requests": 120, "errors": 100}
for answer in [evidence.copy(), {"requests": 120, "errors": 120}, None]:
    source = "verified" if answer == evidence else "fallback"
    print(source, f"{evidence['errors']} errors in {evidence['requests']} requests")
PY
```

Expect one verified result and two fallbacks, all displaying the same measured counts. This comparison checks exact fields only. A real review also needs schema validation, evidence references and checks for unsupported conclusions.

**Try it.** Add an unexpected `"action": "block"` field to the first answer. The check should fall back to stored evidence. No answer can activate a rule.

**Practice 7.3 · Worked example** — Exact field checks prevent unsupported numbers from reaching the summary. In Python a separate type check matters because `100.0 == 100` is true.

1. **Easy** — Try an answer missing `errors`. Predict the source label printed by the demonstration.
2. **Moderate** — Try `100.0` in place of integer 100. Does the original test enforce an integer schema?
3. **Challenge** — Write a predicate that accepts only the exact keys in `evidence`, nonnegative integer counts, errors no greater than requests and an exact match. Test a missing value, a float and a valid answer.

**Knowledge check** — Why render counts from stored evidence even after validation?

<details>
<summary>Hint · 7.3</summary>

Use short-circuit checks so missing keys and a missing response never cause an exception. Check types before equality.

</details>

<details>
<summary>Solutions and reasoning · 7.3</summary>

1. **Easy** — It prints `fallback` because the dictionaries have different keys. The output still uses 100 verified errors.
2. **Moderate** — No. The values compare equal. Add a check such as `type(answer['errors']) is int` after verifying that the field exists.
3. **Challenge** — Use `isinstance(answer, dict) and answer.keys() == evidence.keys() and all(type(v) is int and v >= 0 for v in answer.values()) and answer['errors'] <= answer['requests'] and answer == evidence`. Only the valid answer passes.

**Knowledge check** — The evidence is the authoritative record. A malformed reply or timeout cannot alter the displayed measurements.

</details>

- [ ] I can reject a plausible-looking response that violates the expected schema.

## Project assignment · Add local model reviews

**Key idea** — The application owns the evidence and the decision, even when a model writes the explanation.

1. Use Ollama for two separate local reviews of compact statistics. Ask one reviewer to identify evidence of abuse and the other to look for benign causes. Save the verdict, evidence references, uncertainty and model version in `ai_investigations`. Omit raw request text. Give neither reviewer tools or deployment permissions.
2. Escalate to human review when the reviewers disagree or either abstains. When both support an alert, pass the verified evidence to the explanation step. Record unanimous benign decisions for evaluation. Once enough labels exist, compare this voting rule with a second classifier trained on out-of-fold scores and votes.
3. Have a separate explanation step summarize the verified numbers and the deterministic rule from stage 4. Validate all numbers and condition fields against the stored evidence. Fall back to a template on timeout, unsupported claims or invalid output.

**Pass when** a misleading string in a log cannot change the rule, a model outage still produces a readable report, and the final evaluation compares heuristics alone, ranking and ranking plus review on the same held-out incidents. Record latency and model calls alongside accuracy.

**Practice 7.4 · Worked example** — A useful review record connects a verdict to a small piece of evidence. A local model can cite `window-17` for a count while the application retains control of the condition and replay.

1. **Easy** — List three inputs the reviewer needs and two it should never receive.
2. **Moderate** — Design a fixture where the reviewer cites a nonexistent window. Specify the expected outcome.
3. **Challenge** — Compare three runs on one incident with both reviewers available, one timeout and both offline. Identify what must stay unchanged.

**Knowledge check** — Why test misleading text even when the model only sees summaries?

<details>
<summary>Hint · 7.4</summary>

Separate evidence storage, model output and the final report. A model outage cannot erase the original case.

</details>

<details>
<summary>Solutions and reasoning · 7.4</summary>

1. **Easy** — Provide an evidence ID, the baseline and observed counts. Exclude cookies and authorization headers. Other sensitive raw request fields stay out too.
2. **Moderate** — Supply only `window-17` and return a reference to `window-99`. Reject that explanation, record the validation error and use the stored summary.
3. **Challenge** — The stored counts, rule fields and replay results stay identical. Log available verdicts and failures. Escalate unresolved cases and produce a template report whenever explanation validation fails or models are unavailable.

**Knowledge check** — Untrusted strings can enter summaries accidentally. The test checks that they cannot become instructions or change a proposed action.

</details>

- [ ] I can show an evidence-linked report that remains usable without a model.

## Mini-project · An evidence review test set

Save `practice/reviews.md` with one supported statement, one exaggerated ranking claim, one missing evidence reference, one disagreement and one timeout. For each, write the expected route, evidence ID and fallback text. Use your stage 6 counts to correct the exaggerated claim.

Pass only the stored replay decision and verified evidence to the lesson 8 exercise. A model verdict alone cannot activate anything.

**Completion checklist**

- [ ] Show that every reported number is traceable and that an unsupported claim cannot change a rule.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [6. Measure whether ranking helps](06-ranking.md)  |  [Course overview](../README.md)  |  Next · [8. Simulate a temporary rule](08-simulation.md)
