"""Lesson 12: Deterministic percentile calculation and 4-configuration benchmark selector."""

from __future__ import annotations

from copy import copy
from dataclasses import asdict, dataclass
from datetime import timedelta
from time import perf_counter_ns
from typing import Sequence

from myautowaf.lab import CONFIGS, WEEK, explain, queue, read_rows, scripted_review
from myautowaf.policy import evaluate_policy


def percentile_ms(samples: Sequence[float], p: int) -> float | None:
    """Deterministic nearest-rank percentile on fixed latency samples (ms)."""
    if not samples:
        return None
    if not (1 <= p <= 100):
        raise ValueError("p must be in 1..100")
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, (len(ordered) * p + 99) // 100 - 1))
    return float(ordered[idx])


@dataclass(frozen=True)
class BenchmarkRow:
    name: str
    complexity_rank: int
    incident_recall: float
    campaign_recall: float
    false_alerts_per_day: float
    legitimate_journeys_affected: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    investigation_ms: float | None
    model_calls: int
    unsupported_explanations: int
    safety_gate_overrides: int


def select_best_config(rows: Sequence[BenchmarkRow]) -> BenchmarkRow:
    """Pick the highest-performing configuration with zero safety-gate overrides.

    Tie-breaks strictly in favor of lower complexity_rank (simpler setup wins
    when an added component adds no measurable recall or false-alert benefit).
    """
    eligible = [
        r
        for r in rows
        if r.safety_gate_overrides == 0 and r.legitimate_journeys_affected == 0
    ]
    if not eligible:
        raise ValueError("No eligible configuration with zero safety-gate overrides")
    return max(
        eligible,
        key=lambda r: (
            r.incident_recall,
            r.campaign_recall,
            -r.false_alerts_per_day,
            -r.complexity_rank,
        ),
    )


def _truth(data):
    """Grading only. Keep each campaign together and count its 30-minute incidents."""

    # Retain only positives for scoring. A missing label is never a benign label.
    grades = {}
    for r in read_rows(data.folder / "labels.jsonl"):
        key = (r["zone"], r["event_id"])
        if key in grades:
            raise ValueError("Duplicate grading key")
        grades[key] = (
            r["incident_id"]
            if r["label"] in {"route_scan", "mix_shift", "credential_stuffing"}
            else None
        )
    groups = {}
    for (zone, _), events in data.windows.items():
        for e in events:
            key = (zone, e["event_id"])
            if key not in grades:
                raise ValueError("Missing grade or duplicate event")
            campaign_id = grades.pop(key)
            if campaign_id is not None:
                groups.setdefault((zone, campaign_id), []).append((e["ts"], key))
    if grades:
        raise ValueError("Grading key contains events absent from telemetry")
    truth = {}
    starts = {}
    for campaign, rows in groups.items():
        start = min(rows)[0]
        if start >= data.end:
            continue
        if max(rows)[0] >= data.end:
            raise ValueError("Campaign crosses the evaluation boundary")
        if start < data.test_start:
            if max(rows)[0] >= data.test_start:
                raise ValueError(
                    "Campaign crosses the test boundary. Quarantine the fixture."
                )
            continue
        for stamp, key in rows:
            target = (campaign, (stamp - start) // timedelta(minutes=30))
            truth[key] = target
            starts[target] = min(stamp, starts.get(target, stamp))
    if not truth:
        raise ValueError("Cannot score recall without held-out incidents")
    return truth, starts


def benchmark(data, budget=3, *, select=False):
    """Evaluate real decisions on one chronological split. No labels enter detection."""
    truth, starts = _truth(data)
    actual = set(truth.values())
    campaigns = {c for c, _ in actual}
    days = (data.end - data.test_start).days
    rows = []
    metrics = []
    for rank, config in enumerate(CONFIGS, 1):
        alerts, samples = data.detect(config)
        chosen = queue(alerts, config, budget)
        caught, journeys = set(), set()
        false = overrides = calls = unsupported = escalations = withheld = 0
        first_alerts = {}
        elapsed = 0
        for a in chosen:
            started = perf_counter_ns()
            rule, replay = data.replay(a)
            report = data.investigate(a, replay)
            if config == "ranking+ai_review":
                calls += 2
                if scripted_review(report) == "explain":
                    calls += 1
                    unsupported += explain(replay, True).source != "verified"
                else:
                    escalations += 1
            decision = evaluate_policy(case=a.case, replay=replay)
            recommended = decision.rule_recommendation == "recommended"
            withheld += not recommended
            overrides += bool(replay.reasons) and recommended
            elapsed += (perf_counter_ns() - started) / 1e6
            matched = set()
            for e in a.events:
                target = truth.get((e["zone"], e["event_id"]))
                if target is not None:
                    matched.add(target)
                    delay = (a.case.end - starts[target]).total_seconds()
                    first_alerts[target] = min(delay, first_alerts.get(target, delay))
                elif recommended and rule.matches(e):
                    journeys.add((e["zone"], e["ts"].date(), e["client_id"]))
            false += not matched
            caught.update(matched)

        row = BenchmarkRow(
            config,
            rank,
            len(caught) / len(actual),
            len({c for c, _ in caught}) / len(campaigns),
            false / (days * len(data.counts)),
            len(journeys),
            *(percentile_ms(samples, p) for p in (50, 95, 99)),
            elapsed,
            calls,
            unsupported,
            overrides,
        )
        rows.append(row)
        metrics.append(
            dict(
                asdict(row),
                samples=len(samples),
                first_alert_seconds=sorted(first_alerts.values()),
                false_alerts=false,
                zone_days=days * len(data.counts),
                reviews=len(chosen),
                escalations=escalations,
                withheld=withheld,
                incident_hits=len(caught),
                incidents=len(actual),
                campaigns=len(campaigns),
            )
        )
    result = {
        "test_start": data.test_start.isoformat(),
        "end": data.end.isoformat(),
        "budget": budget,
        "rows": metrics,
    }
    if select:
        result["winner"] = select_best_config(rows).name
    return result


def scorecard(data, budget=3):
    """Select on validation data, then disclose the fixed choice on held-out data."""
    if data.end - data.start < 3 * WEEK:
        raise ValueError("Use --days 21 for warm-up, validation and held-out weeks")
    validation = copy(data)
    validation.end = data.test_start
    validation.test_start = validation.end - WEEK
    tuning = benchmark(validation, budget, select=True)
    chosen = tuning["winner"]
    test = benchmark(data, budget)
    return {"selected": chosen, "validation": tuning, "test": test}


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    from myautowaf.lab import Dataset

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--budget", type=int, default=3)
    args = parser.parse_args()
    result = scorecard(Dataset(args.folder), args.budget)
    text = json.dumps(result, indent=2)
    (args.folder / "scorecard.json").write_text(text + "\n")
    print(text)
