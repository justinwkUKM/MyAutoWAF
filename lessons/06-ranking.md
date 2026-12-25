# 6. Measure whether ranking helps

Advanced · [MyAutoWAF learning project](../README.md)

**Goal** — Decide whether a model improves a reviewer’s limited daily queue.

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

## 1. Rank before you train

**Key idea** — An ordering only matters when it changes what the reviewer sees.

A reviewer can open only three cases today. Five candidates are labeled A through E. Later investigation confirms that A, C and E were genuine incidents. One more genuine incident, F, never reached the candidate list.

| Ranking | First | Second | Third | Fourth | Fifth |
| --- | --- | --- | --- | --- | --- |
| Existing rules | A | B | C | D | E |
| Trial model | E | A | C | B | D |

Before running the code, circle the correct alerts in the first three columns. **Precision** asks how many reviewed alerts were correct. **Recall** asks how many of all genuine incidents reached the reviewer.

**Practice 6.1 · Worked example** — A ranking changes which cases get reviewed first. With one slot, the first item decides the entire outcome. An incident absent from the queue cannot be recovered by sorting.

1. **Easy** — With one review slot, which case does each ranking select? Are both correct?
2. **Moderate** — With two slots, list the true and false alerts selected by each ranking.
3. **Challenge** — Find every review budget from one through five at which the model finds strictly more genuine incidents.

**Knowledge check** — Can a ranking improve the detector’s maximum possible recall on this fixed set?

<details>
<summary>Hint · 6.1</summary>

Read each row from left to right and keep a running tally. F never appears in either row.

</details>

<details>
<summary>Solutions and reasoning · 6.1</summary>

1. **Easy** — Rules select A and the model selects E. Both cases are genuine.
2. **Moderate** — Rules select A and B, one true and one false. The model selects E and A, both true.
3. **Challenge** — For budgets 1–5 the rules find 1, 1, 2, 2, 3 and the model finds 1, 2, 3, 3, 3. The advantage appears at 2, 3 and 4.

**Knowledge check** — No. Only three of the four genuine incidents reached the candidate set.

</details>

- [ ] I can compare the same rankings at more than one review budget.

## 2. Calculate both measures

**Key idea** — Precision measures the selected set. Recall measures the genuine cases reached.

```bash
python3 - <<'PY'
actual = set("ACEF")
budget = 3
for name, ranking in [("rules", "ABCDE"), ("model", "EACBD")]:
    reviewed = set(ranking[:budget])
    correct = reviewed & actual
    precision = len(correct) / len(reviewed)
    recall = len(correct) / len(actual)
    print(name, f"precision={precision:.1%}", f"recall={recall:.1%}")
PY
```

The rules give 66.7% precision and 50.0% recall. The model gives 100.0% precision and 75.0% recall. Even a perfect ordering cannot recover F because the detector missed it upstream.

**Try it.** Raise the budget to five. Both rankings now give 60% precision and 75% recall. This is why comparisons need the same review budget. The rankings are invented for practice. No model has been trained yet.

**Practice 6.2 · Worked example** — A missed incident belongs in the recall denominator even when the model never saw it. For example, finding two real cases out of five gives 40% recall regardless of queue length.

1. **Easy** — Set `budget = 2`. Predict and then run the example.
2. **Moderate** — Change the answer key to A, C and E only and return the budget to three. Which metric changes?
3. **Challenge** — Handle zero reviews and zero confirmed incidents without dividing by zero. Explain what the output should say.

**Knowledge check** — Why record the number reviewed next to precision?

<details>
<summary>Hint · 6.2</summary>

Write the denominator beside each metric. A false positive and a missed case change different denominators.

</details>

<details>
<summary>Solutions and reasoning · 6.2</summary>

1. **Easy** — Rules give 50% precision and 25% recall. The model gives 100% precision and 50% recall.
2. **Moderate** — Precision stays at 66.7% and 100%. Recall rises to 66.7% and 100% because F was removed from the denominator. This overstates end-to-end performance if F was genuine.
3. **Challenge** — Use `len(correct) / len(reviewed) if reviewed else None` and the analogous guard for `actual`. Display `N/A` for undefined values. With genuine cases but zero reviews, recall is zero while precision is undefined.

**Knowledge check** — A perfect result on a single reviewed case says little about how many real incidents were missed.

</details>

- [ ] I can calculate both metrics and handle empty populations.

## 3. Plan a fair test

**Key idea** — A realistic test uses only information available at prediction time.

Draw three time periods. Train on the earliest, choose your cutoff on the middle period and score once on the latest. If one incident crosses a boundary, keep all its windows together or exclude it from that comparison. Otherwise the model may be tested on an incident it already saw.

**Practice 6.3 · Worked example** — A time split should mimic using past information to judge a future case. Suppose weeks 1–3 are training, week 4 is validation and week 5 is the final test. Change model settings only before examining week 5.

1. **Easy** — Which week should you use to choose a score cutoff?
2. **Moderate** — An incident starts late in week 4 and ends in week 5. Propose a split that keeps it out of both tuning and final scoring.
3. **Challenge** — A feature reports the total number of requests an incident will eventually contain. Explain why this is unfair and replace it.

**Knowledge check** — Can you keep tuning after looking at final test results and still call that set untouched?

<details>
<summary>Hint · 6.3</summary>

Ask whether the feature existed at the moment a real alert would have been raised.

</details>

<details>
<summary>Solutions and reasoning · 6.3</summary>

1. **Easy** — Week 4, the validation period.
2. **Moderate** — Quarantine the entire boundary incident from those two sets and document the exclusion. Never put early windows in validation and late ones in the final test.
3. **Challenge** — The final count includes future events. Use the count available up to the scoring timestamp and recompute features using that same cutoff for every example.

**Knowledge check** — No. It has become part of model selection. Reserve a new future period for an independent comparison.

</details>

- [ ] I can draw a chronological split and identify information from the future.

## Project assignment · Compare a trained model with the rules

**Key idea** — A model comparison needs a consistent workload, a deadline and independent labels.

1. Expand the generator to several weeks with varied traffic, different seeds and new incidents. Reserve later weeks for validation and final testing. Keep every window of an incident in one split. Hide fixture names, labels and generator IDs from the features. *(You can also run [`scripts/generate_traffic.py`](../scripts/generate_traffic.py) with `--days 21` to generate a multi-week dataset immediately.)*
2. Use scikit-learn to train logistic regression on the earliest labeled candidates. Store the model version, score and cutoff in `ml_predictions`. Compare it with the original ranking at the same daily review budget. Choose the cutoff on validation data and freeze it before the final test.
3. Measure incident precision, incident recall, false alerts per zone per day and time to first alert. Count incidents missed by the initial heuristics in overall recall. Record how many candidates reach the next stage.

**Pass when** the comparison shows which cases the model improved and which it missed. Retain the simpler ranking if the model adds no measurable benefit. Report synthetic results separately from any future evaluation on authorized logs.

**Practice 6.4 · Worked example** — A model earns its place by improving an agreed outcome at the same operating cost. Decide what you will measure before looking at the final results.

1. **Easy** — Write a fair comparison with a limit of ten reviews per zone each day.
2. **Moderate** — Rules find 7 genuine incidents in 10 reviews and a model finds 8. There were 12 genuine incidents overall. Compute both pairs of metrics.
3. **Challenge** — The model finds one extra case but delays the first alert from 3 to 25 minutes. Your predeclared maximum is 10 minutes. Make and justify a decision.

**Knowledge check** — Why save the model version and cutoff with each prediction?

<details>
<summary>Hint · 6.4</summary>

Write the acceptance criteria before selecting a winner. Check quality and time separately.

</details>

<details>
<summary>Solutions and reasoning · 6.4</summary>

1. **Easy** — Give both methods the same candidate set, zones, days and maximum of ten reviews per zone per day. Use the same independently labeled incidents.
2. **Moderate** — Rules give 70% precision and 58.3% recall. The model gives 80% precision and 66.7% recall.
3. **Challenge** — Retain the rules for this trial because the model missed the timing requirement. Investigate the delay on development data and repeat on fresh held-out data.

**Knowledge check** — A future reviewer needs the decision settings to reproduce and interpret the ranking.

</details>

- [ ] I can justify a model choice using measured quality, workload and delay.

## Mini-project · A ranking scorecard

Save `practice/ranking.md` with the results for budgets 1, 2, 3, 4 and 5. For each method, record correct alerts, reviews used, precision and recall. State which method you would choose at budget three, why incident F matters and how you would split future data.

Use your scorecard in lesson 7 to test a claim that the model caught every incident.

**Completion checklist**

- [ ] Recompute precision and recall for one budget without the script. Confirm that honest end-to-end recall never exceeds 75% in this fixture.
- [ ] Save one prediction alongside the result and explain why they agreed or differed.

---

Previous · [5. Review an incident](05-review.md)  |  [Course overview](../README.md)  |  Next · [7. Check an AI explanation](07-explanations.md)
