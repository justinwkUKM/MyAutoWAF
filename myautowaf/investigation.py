"""Lesson 11: Background tiered investigation with decision-time deployment context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from myautowaf.replay import ReplayResult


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
    plausible_causes: tuple[str, ...]


def investigate_window(
    *,
    zone: str,
    window_requests: int,
    window_errors: int,
    decision_ts: str,
    replay: ReplayResult,
    deployments: Iterable[DeploymentRecord] = (),
) -> InvestigationReport:
    """Combine replay results with trusted deployment records available at decision_ts.

    Deployment context enriches plausible_causes for human review, but never
    hides the anomaly and never waives any replay safety gate.
    """
    causes = tuple(
        f"{d.record_id} ({d.ts}): {d.summary} on {d.route}"
        for d in deployments
        if d.zone == zone and d.ts <= decision_ts
    )
    return InvestigationReport(
        zone=zone,
        window_requests=window_requests,
        window_errors=window_errors,
        anomaly_visible=window_errors > 0,
        rule_recommended=replay.recommended,
        replay_reasons=replay.reasons,
        plausible_causes=causes,
    )
