# 7. Check an AI explanation

Advanced · [MyAutoWAF learning project](../README.md)

**Goal** — Separate observed counts from inferred causes, route two-reviewer disagreements safely, and enforce strict schema validation so a hallucinated or timed-out LLM response always falls back to verified evidence.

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
    C -- "Both benign" --> REC["Record benign for evaluation"]
    C -- "Disagree / abstain" --> ESC["Escalate to human review"]
```

## What you need

- Python 3 (standard library only — no model or cloud account required)
- Save your lab notes in `practice/lesson-07/`

---

## Step 1 · Separate observed facts from inferences

Compare two candidate dashboard summaries for the `shop.test` incident:

- **A:** *"The shop returned 100 errors in 120 requests. The cause is unknown."*
- **B:** *"An automated attacker sent all 120 requests. Blocking the site is safe."*

**A** is grounded in stored counts. **B** invents a cause (*"automated attacker"*), ignores the `20` ordinary requests, and recommends an unsafe action. Every claim in a review summary must be traceable to a stored record—and zero historical matches never *guarantees* the next visitor is unaffected.

---

## Step 2 · Apply the two-reviewer routing table

Imagine two independent local reviewers each vote `alert`, `benign`, or `abstain` (insufficient evidence). Out of all `3 × 3 = 9` ordered pairs:

| Reviewer A | Reviewer B | Next step |
| --- | --- | --- |
| `alert` | `alert` | Generate & validate explanation (still no auto-block!) |
| `benign` | `benign` | Record benign decision for future evaluation |
| Any disagreement or `abstain` (7 pairs) | — | **Escalate to human review** with both verdicts and stored counts |

Notice that even two `abstain` votes match each other, yet still escalate because the evidence is unresolved.

---

## Step 3 · Run a strict schema & citation check in Python

A loose `==` check in Python treats `100.0 == 100` as `True`, and skipping citation checks allows an explanation to claim numbers without pointing to a real record. Run this strict validator that requires **exact keys, exact integer types (`type(v) is int`), bounds (`errors <= requests`), and a nonempty set of citations matching the exact `(zone, incident_id, evidence_version)` and claimed counts**:

```bash
python3 - <<'PY'
evidence = {"requests": 120, "errors": 100}
records = {
    "ev-shop-01": {
        "zone": "shop.test", "incident_id": "shop-01",
        "evidence_version": "v1", "claims": {"requests": 120, "errors": 100},
    },
    "ev-docs-01": {
        "zone": "docs.test", "incident_id": "docs-01",
        "evidence_version": "v1", "claims": {"requests": 120, "errors": 0},
    },
}

def is_valid(answer, citations):
    if not (
        isinstance(answer, dict)
        and answer.keys() == evidence.keys()
        and all(type(v) is int and v >= 0 for v in answer.values())
        and answer["errors"] <= answer["requests"]
        and answer == evidence
    ):
        return False
    if not citations:
        return False
    for cid in citations:
        rec = records.get(cid)
        if not rec or rec["zone"] != "shop.test" or rec["incident_id"] != "shop-01" or rec["evidence_version"] != "v1":
            return False
        if rec["claims"] != answer:
            return False
    return True

samples = [
    ("valid_citation", {"requests": 120, "errors": 100}, {"ev-shop-01"}),
    ("missing_cite",   {"requests": 120, "errors": 100}, None),
    ("empty_cite",     {"requests": 120, "errors": 100}, set()),
    ("unrelated_cite", {"requests": 120, "errors": 100}, {"ev-docs-01"}),
    ("wrong_count",    {"requests": 120, "errors": 120}, {"ev-shop-01"}),
    ("extra_action",   {"requests": 120, "errors": 100, "action": "block"}, {"ev-shop-01"}),
    ("float_type",     {"requests": 120, "errors": 100.0}, {"ev-shop-01"}),
]

for label, ans, cites in samples:
    source = "verified" if is_valid(ans, cites) else "fallback"
    print(f"{label:15s} -> {source:8s} | {evidence['errors']} errors in {evidence['requests']} requests")
PY
```

**Expected output:** Only `valid_citation` prints `verified`. Missing, empty, and unrelated citations—along with wrong counts, extra fields, and float types—all print `fallback` and render directly from stored `evidence`.

---

## Step 4 · Mini-project: save your evidence review test set

Create `practice/lesson-07/reviews.md` with five short test cases, each listing the **input**, **expected route** (`verified` / `escalate` / `fallback`), **evidence ID**, and **safe output text**:
1. One supported statement (`100 errors in 120 requests`).
2. One exaggerated ranking claim (*"the model caught every incident"* — corrected using your Lesson 6 scorecard showing `75%` recall because `F` was missed).
3. One invalid evidence reference (model cites `window-99` when only `window-17` exists → `fallback`).
4. One reviewer disagreement (`alert` vs. `benign` → `escalate`).
5. One model timeout (`None` → `fallback`).

Pass only the stored replay decision and verified evidence to Lesson 8 — a model verdict alone can never activate a rule.

---

## Quick self-check (optional)

1. Why is `"120 requests"` an observation while `"120 different visitors"` is an unsupported inference?
2. How many of the 9 ordered pairs of `(alert, benign, abstain)` escalate to a human reviewer?
3. Why does `validate_counts_answer` check `type(v) is int` instead of relying on `answer == evidence`?
4. Why render counts from stored `evidence` even when `answer` passed validation?
5. Why test prompt-injection / misleading strings even when a model only receives compact summaries?

<details>
<summary>Answers & explanations</summary>

1. The log counts HTTP requests, not unique people—one client can send many requests.
2. **Seven** (all six disagreements plus double abstention). Only unanimous `alert` and unanimous `benign` bypass escalation.
3. In Python `100.0 == 100` and `True == 1` evaluate to `True`; checking `type(v) is int` enforces a strict integer schema.
4. Stored evidence is the authoritative record; a malformed reply or timeout can never alter displayed numbers.
5. Untrusted strings can slip into summaries accidentally; testing proves they cannot become instructions or alter a proposed rule.

</details>

- [ ] I ran the strict validator and verified that wrong counts, extra fields, floats, and `None` all trigger `fallback`.
- [ ] I saved my five-case test set in `practice/lesson-07/reviews.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

1. **Local dual review (`ai_investigations`):** Use Ollama for two independent local reviews of compact statistics—one looking for abuse evidence, one looking for benign causes. Store verdict, evidence IDs, uncertainty, and `model_version`. Omit raw request text and grant neither reviewer tools or deployment permissions.
2. **Routing & explanation:** Escalate disagreements and abstentions to human review; log unanimous benign verdicts for evaluation. When both support an alert, run a separate explanation step over the verified counts and deterministic Stage 4 rule, validating every number, condition field, and cited evidence ID against stored records with a template fallback on timeout or mismatch.
3. **Comparative evaluation:** Compare heuristics alone, ranking, and ranking + AI review on the same held-out incidents, recording latency and model calls alongside accuracy.

**Pass when:** a misleading string cannot change a rule, a model outage still produces a readable template report, and every displayed number traces to a stored record.

</details>

---

Previous · [6. Measure whether ranking helps](06-ranking.md)  |  [Course overview](../README.md)  |  Next · [8. Simulate a temporary rule](08-simulation.md)
