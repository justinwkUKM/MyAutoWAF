# Solution 11 · Investigate the error burst

Run [Lesson 11](../../lessons/11-tiered-investigation.md) from the reference checkout. After generating the 8-day fixture, reproduce the decision with the [shared lab reader](../../myautowaf/lab.py).

```bash
python3 - <<'PY'
from pathlib import Path
from myautowaf.lab import Dataset
from myautowaf.investigation import investigate_window

data = Dataset(Path("generated"))
alerts, _ = data.detect("stateful")
alert = next(a for a in alerts if a.case.incident_id == "shop.test-20260108-0500")
_, replay = data.replay(alert)
for records in ([], data.deployments):
    print(investigate_window(detector_decision=alert.verdict,
          decision_ts=alert.case.end.isoformat(), replay=replay, deployments=records))
PY
```

Both reports contain 55 errors in 69 requests. The route rule matches 8 of the 14 ordinary requests. Both current impact and 8,906 historical matches disqualify it. Only the second report gives the recent catalog release as a possible explanation.

The [investigator](../../myautowaf/investigation.py) reads the detector verdict. The reference test checks a quiet window with one error and excludes future releases.
