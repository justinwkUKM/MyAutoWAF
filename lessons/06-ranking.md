# 6. Measure whether ranking helps

Advanced · [MyAutoWAF learning project](../README.md)

**Goal** — Compare two alert rankings under the same daily review budget, see why an upstream miss caps end-to-end recall, and design a leak-free chronological split before training any model.

## Before you start · The big picture

The manager only has time to inspect 3 incident folders before closing. Putting the 3 real problems at the top of the stack saves the day (*ranking*), but no amount of sorting can surface a 4th problem that the guard never wrote down (*upstream recall limit*).

**Budgeted evaluation** compares a model against existing rules under the same daily review cap using **precision** and **end-to-end recall**, tested on strictly **chronological splits** to prevent future leakage. Here is how both rankings compare under a three-case daily budget:

![Budgeted ranking and upstream recall ceiling animation](../assets/anim-06-ranking.gif)

```mermaid
flowchart LR
    ALL["4 real incidents (A, C, E, F)"] --> Q["Queue: A..E (F missed upstream)"]
    Q --> B["Top-3 daily budget"]
    B --> M["Precision = hits / 3 · Recall = hits / 4"]
```

## What you need

- Python 3 (standard library only — no installation needed)
- Save your lab notes in `practice/lesson-06/`

---

## Step 1 · Inspect the queue before writing code

Suppose a reviewer can open **only 3 cases today**. Five candidates (`A` through `E`) reached the queue. Later investigation confirms that **`A`, `C`, and `E`** were genuine incidents—and one more genuine incident, **`F`**, never reached the queue at all (`4` real incidents total).

| Ranking | 1st | 2nd | 3rd | 4th | 5th |
| --- | --- | --- | --- | --- | --- |
| Existing rules | **A** | B | **C** | D | **E** |
| Trial model | **E** | **A** | **C** | B | D |

Before running the script, count how many genuine incidents each ranking puts in its **top 3**:
- **Precision** = `correct reviewed ÷ total reviewed` (accuracy of the cases you opened).
- **End-to-end recall** = `correct reviewed ÷ all genuine incidents` (including `F`!).

---

## Step 2 · Run the budgeted evaluation in Python

Run this snippet across budgets `1` through `5` to compare both rankings under the exact same review cap:

```bash
python3 - <<'PY'
actual = set("ACEF")

for budget in range(1, 6):
    print(f"--- Budget = {budget} ---")
    for name, ranking in [("rules", "ABCDE"), ("model", "EACBD")]:
        reviewed = set(ranking[:budget])
        correct = reviewed & actual
        precision = len(correct) / len(reviewed) if reviewed else None
        recall = len(correct) / len(actual) if actual else None
        p_str = f"{precision:.1%}" if precision is not None else "N/A"
        r_str = f"{recall:.1%}" if recall is not None else "N/A"
        print(f"  {name:5s}  hits={len(correct)}/{budget}  precision={p_str:6s}  recall={r_str}")
PY
```

**Expected highlights:**
- At **Budget = 3**: `rules` gets `66.7%` precision / `50.0%` recall (`2/4`); `model` gets `100.0%` precision / `75.0%` recall (`3/4`).
- At **Budget = 5**: both give `60.0%` precision and `75.0%` recall — proving why you must compare methods at the **same** realistic budget.
- **Recall never exceeds `75.0%`** because `F` was missed upstream before ranking even ran.

---

## Step 3 · Plan a leak-free chronological split

To evaluate a real model fairly, split your data strictly by time — **never** randomly shuffle windows:

1. **Weeks 1–3 (Train):** Fit the model on earlier labeled incidents.
2. **Week 4 (Validation):** Pick your score cutoff and tune settings.
3. **Week 5 (Final test):** Freeze the model and cutoff, then score **once**.

Two leakage traps to avoid:
- **Boundary-crossing incidents:** If an incident starts late in Week 4 and ends in Week 5, **quarantine** the whole incident out of both sets rather than splitting its windows across validation and test.
- **Future features:** Never use a feature like *"total requests the incident will eventually contain"* — compute every feature using only data available up to the scoring timestamp.

---

## Step 4 · Mini-project: save your ranking scorecard

Create `practice/lesson-06/ranking.md` with:
1. A scorecard table for budgets `1` through `5` (showing method, hits, reviews used, precision, and recall).
2. Which ranking you would choose at budget `3` and why incident `F` matters.
3. A 3-line chronological split plan (`train` / `validation` / `test`) and how you will handle a boundary-crossing incident.

Carry your scorecard into Lesson 7 to test an exaggerated AI claim that *"the model caught every incident."*

---

## Quick self-check (optional)

1. At which budgets (`1` through `5`) does the trial model find strictly more genuine incidents than the rules?
2. If you accidentally removed `F` from `actual`, why would your reported recall become misleading?
3. What should precision and recall return when `reviewed == 0` and there are `4` real incidents?
4. If you keep tuning your model after looking at Week 5 test results, is Week 5 still an untouched final test?
5. Suppose a model finds 1 extra incident in 10 reviews, but delays the first alert from 3 minutes to 25 minutes against a 10-minute SLA. Should you ship it?

<details>
<summary>Answers & explanations</summary>

1. Budgets `2`, `3`, and `4` (model finds `2, 3, 3` vs. rules `1, 2, 2`). At `1` and `5` they tie.
2. Recall would jump from `75%` to `100%`, hiding the fact that 1 of 4 real incidents was missed upstream.
3. Precision is undefined (`N/A`, avoid dividing by zero); recall is `0.0%` (`0/4`).
4. **No.** Week 5 has become part of model selection; you need a new future period for an independent test.
5. **No.** Keep the simpler rules for now because the model violates the timing requirement; fix the delay on dev data and re-test on fresh held-out data.

</details>

- [ ] I ran the budgeted evaluation across budgets `1–5` and confirmed end-to-end recall caps at `75%`.
- [ ] I saved my scorecard in `practice/lesson-06/ranking.md`.

---

<details>
<summary>Second-pass build spec (optional — return here after Stage 4)</summary>

1. **Multi-week dataset:** Expand the generator to several weeks with varied seeds and new incidents, keeping every window of an incident in one chronological split and excluding fixture names, labels, and generator IDs from features. *(You can run [`scripts/generate_traffic.py`](../scripts/generate_traffic.py) with `--days 21` to generate a multi-week dataset immediately.)*
2. **Model training (`ml_predictions`):** Train a `scikit-learn` logistic regression ranker on the earliest labeled candidates. Save `model_version`, `score`, and the validation-frozen `cutoff` with every prediction.
3. **Evaluation metrics:** Compare against the existing rules at the exact same daily review budget, measuring incident precision, end-to-end incident recall (including upstream misses), false alerts per zone per day, and time to first alert.

**Pass when:** the comparison clearly shows which incidents the model improved and which it missed, you retain the simpler rules if the model adds no measurable value, and synthetic results are reported separately from any future authorized-log evaluation.

</details>

---

Previous · [5. Review an incident](05-review.md)  |  [Course overview](../README.md)  |  Next · [7. Check an AI explanation](07-explanations.md)
