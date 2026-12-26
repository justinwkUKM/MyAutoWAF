"""Lesson 11: Background tiered investigation with decision-time deployment context."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from myautowaf.detector import Decision
from myautowaf.replay import ReplayResult, utc


@dataclass(frozen=True)
class DeploymentRecord:
    record_id: str
    zone: str
    ts: str
    event_type: str
    route: str
    source: str
    summary: str


@dataclass(frozen=True)
class InvestigationReport:
    zone: str
    window_requests: int
    window_errors: int
    anomaly_visible: bool
    rule_recommended: bool
    replay_reasons: tuple[str, ...]
    available_records: tuple[str, ...]
    plausible_causes: tuple[str, ...]


def investigate_window(
    *,
    detector_decision: Decision,
    decision_ts: str,
    replay: ReplayResult,
    deployments: Iterable[DeploymentRecord] = (),
) -> InvestigationReport:
    """Combine replay results with trusted deployment records available at decision_ts.

    Deployment context enriches plausible_causes for human review, but never
    hides the anomaly and never waives any replay safety gate.
    """
    zone = replay.case.zone
    if utc(decision_ts) < replay.case.end:
        raise ValueError("Decision predates incident end")
    available = [
        d
        for d in deployments
        if d.zone == zone
        and utc(d.ts) <= utc(decision_ts)
        and (d.event_type, d.source)
        in {("deployment", "ci-deploy-log"), ("maintenance", "ops-schedule")}
    ]
    causes = tuple(
        f"{d.record_id} ({d.ts}): {d.summary} on {d.route}"
        for d in available
        if replay.case.start - timedelta(minutes=30) <= utc(d.ts) <= replay.case.start
    )
    return InvestigationReport(
        zone=zone,
        window_requests=replay.requests,
        window_errors=replay.errors,
        anomaly_visible=detector_decision == "REVIEW",
        rule_recommended=replay.recommended,
        replay_reasons=replay.reasons,
        available_records=tuple(d.record_id for d in available),
        plausible_causes=causes,
    )
