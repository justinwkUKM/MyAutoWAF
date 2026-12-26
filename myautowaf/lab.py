"""Local fixture reader and shared, label-free detection for Lessons 12 and 13."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from myautowaf.baselines import compute_baseline, floor_to_window
from myautowaf.detector import Candidate, evaluate_window, group_candidates
from myautowaf.explanations import (
    EvidenceRecord,
    build_grounded_explanation,
    route_dual_review,
)
from myautowaf.investigation import DeploymentRecord, investigate_window
from myautowaf.links import IncidentSummary
from myautowaf.replay import (
    STEP,
    WEEK,
    CandidateRule,
    Case,
    build_history_coverage,
    replay_rule,
    utc,
)

DAY = timedelta(days=1)
CONFIGS = ("stateless", "stateful", "stateful+ranking", "ranking+ai_review")


def read_rows(path: Path):
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            yield json.loads(line)


def dominant(values):
    return Counter(values).most_common(1)[0][0]


@dataclass
class Alert:
    case: Case
    events: list[dict]
    summary: IncidentSummary
    baselines: list[float]
    verdict: str

    @property
    def errors(self):
        return [e for e in self.events if e["status"] >= 400]

    @property
    def priority(self):
        # A transparent ranking heuristic: number of errors from the busiest network.
        return max(Counter(e["asn"] for e in self.errors).values(), default=0)


class Dataset:
    def __init__(self, folder: Path):
        self.folder = folder
        manifest = json.loads((folder / "manifest.json").read_text())
        self.start = utc(manifest["start_ts"])
        self.end = self.start + manifest["days"] * DAY
        if manifest["days"] < 8:
            raise ValueError("Generate at least eight days of traffic")
        self.test_start = self.end - (WEEK if manifest["days"] >= 21 else DAY)
        self.counts = defaultdict(dict)
        for row in read_rows(folder / "windows.jsonl"):
            counts, stamp = self.counts[row["zone"]], utc(row["start"])
            if stamp in counts:
                raise ValueError("Duplicate collector receipt")
            counts[stamp] = row["count"]
        self.deployments = [
            DeploymentRecord(**r) for r in read_rows(folder / "deployments.jsonl")
        ]
        self.windows = defaultdict(list)
        for e in read_rows(folder / "events.jsonl"):
            e["ts"] = utc(e["ts"])
            self.windows[e["zone"], floor_to_window(e["ts"])].append(e)

    def history(self, case):
        end = case.history_end
        coverage = build_history_coverage(
            zone=case.zone,
            start_ts=end - WEEK,
            end_ts=end,
            window_counts=self.counts[case.zone],
        )
        history = [
            e
            for i in range(1008)
            for e in self.windows.get((case.zone, end - WEEK + i * STEP), ())
        ]
        return coverage, history

    def baseline(self, zone, t):
        samples = []
        for i in range(1, 8):
            stamp = t - i * DAY
            n = self.counts[zone].get(stamp)
            samples.append(n if n == len(self.windows.get((zone, stamp), ())) else None)
        return compute_baseline(samples).median_value

    def detect(self, config):
        """Time only the local per-request predicate/accumulator, excluding file I/O."""
        if config not in CONFIGS:
            raise ValueError(f"Unknown config: {config}")
        signature_only = config == "stateless"
        candidates, samples, baselines = [], [], {}
        for (zone, t), events in sorted(self.windows.items()):
            if not self.test_start <= t < self.end:
                continue
            triggered = False
            errors = 0
            for e in events:
                before = perf_counter_ns()
                if signature_only:
                    triggered |= e["route"] == "/unmatched"
                else:
                    errors += e["status"] >= 400
                samples.append((perf_counter_ns() - before) / 1e6)
            if not signature_only:
                baselines[zone, t] = self.baseline(zone, t)
                triggered = (
                    evaluate_window(
                        baselines[zone, t],
                        len(events),
                        errors,
                        complete=self.counts[zone].get(t) == len(events),
                    )
                    == "REVIEW"
                )
            if not triggered:
                continue
            bad = [e for e in events if e["status"] >= 400] or events
            pairs = Counter((e["method"], e["route"]) for e in bad)
            candidates.append(
                Candidate(
                    zone,
                    "burst",
                    t,
                    dominant(e["ja4"] for e in bad),
                    frozenset(
                        pair
                        for pair, n in pairs.items()
                        if n >= 2 and pair[1] != "/unmatched"
                    ),
                    dominant(f"{e['status'] // 100}xx" for e in bad),
                )
            )
        alerts = []
        for group in group_candidates(candidates):
            first, last = group.candidates[0], group.candidates[-1]
            zone = group.zone
            name = f"{zone}-{first.window_start:%Y%m%d-%H%M}"
            events = [
                e for c in group.candidates for e in self.windows[zone, c.window_start]
            ]
            # Version only the observations available when this incident closed.
            version = sha256(
                json.dumps(events, default=str, sort_keys=True).encode()
            ).hexdigest()
            case = Case(
                zone, name, version, first.window_start, last.window_start + STEP
            )
            summary = IncidentSummary(
                name,
                zone,
                first.group_key,
                frozenset(r for c in group.candidates for _, r in c.anomalous_pairs),
                first.dominant_error_class,
            )
            alerts.append(
                Alert(
                    case,
                    events,
                    summary,
                    [
                        baselines[zone, c.window_start]
                        for c in group.candidates
                        if not signature_only
                    ],
                    "REVIEW",
                )
            )
        return sorted(alerts, key=lambda a: a.case.start), samples

    def replay(self, alert, broad=False):
        case = alert.case
        coverage, history = self.history(case)
        errors = alert.errors or alert.events
        asn = dominant(e["asn"] for e in errors)
        # Define the suspect cohort independently of the candidate ASN. A
        # fingerprint can change across windows in the same incident.
        by_slot = defaultdict(Counter)
        for e in alert.errors:
            by_slot[floor_to_window(e["ts"])][e["ja4"]] += 1
        fingerprints = {
            fp
            for counts in by_slot.values()
            for fp, n in counts.items()
            if fp and n * 5 >= counts.total() * 4
        }

        def suspect(e):
            return e["ja4"] in fingerprints if fingerprints else e["status"] >= 400

        conditions = (
            {"asn": asn}
            if fingerprints
            else {"route": dominant(e["route"] for e in errors)}
        )
        rule = CandidateRule(
            case.incident_id + ("-site" if broad else "-candidate"),
            case.zone,
            {} if broad else conditions,
        )
        result = replay_rule(
            rule,
            case=case,
            suspicious_events=filter(suspect, alert.events),
            benign_now_events=[e for e in alert.events if not suspect(e)],
            historical_events=history,
            coverage=coverage,
        )
        return rule, result

    def investigate(self, alert, replay):
        return investigate_window(
            detector_decision=alert.verdict,
            decision_ts=alert.case.end.isoformat(),
            replay=replay,
            deployments=self.deployments,
        )


def explain(replay, online):
    case = replay.case
    evidence = {"requests": replay.requests, "errors": replay.errors}
    record = EvidenceRecord(
        "counts", case.zone, case.incident_id, case.evidence_version, evidence
    )
    return build_grounded_explanation(
        dict(evidence) if online else None,
        evidence=evidence,
        zone=case.zone,
        incident_id=case.incident_id,
        evidence_version=case.evidence_version,
        evidence_records={"counts": record},
        cited_evidence_ids={"counts"} if online else None,
    )


def scripted_review(report):
    first = "alert" if report.anomaly_visible else "abstain"
    second = "benign" if report.plausible_causes else "alert"
    return route_dual_review(first, second)


def queue(alerts, config, budget):
    if budget < 1:
        raise ValueError("Review budget must be positive")
    days = defaultdict(list)
    for a in alerts:
        days[a.case.start.date()].append(a)
    selected = []
    for pending in days.values():
        if config in CONFIGS[2:]:
            pending.sort(key=lambda a: -a.priority)
        selected.extend(pending[:budget])
    return selected
