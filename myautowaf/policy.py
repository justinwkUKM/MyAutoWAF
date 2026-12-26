"""Phase 2: Deterministic policy engine uniting replay, review, and simulation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from myautowaf.explanations import Verdict
from myautowaf.replay import ReplayResult

InvestigationStatus = Literal["open", "dismissed", "reopened"]
RuleRecommendation = Literal["recommended", "withheld"]


@dataclass(frozen=True)
class RuleApproval:
    incident_id: str
    zone: str
    rule_version: str
    evidence_version: str
    reviewer: str
    submission_id: str


@dataclass(frozen=True)
class DecisionRecord:
    incident_id: str
    zone: str
    rule_version: str
    evidence_version: str
    counts: dict[str, int]
    failed_checks: tuple[str, ...]
    investigation_status: InvestigationStatus
    rule_recommendation: RuleRecommendation
    reviewer_action: str | None
    simulation_allowed: bool


def evaluate_policy(
    *,
    incident_id: str,
    zone: str,
    evidence_version: str,
    counts: dict[str, int],
    replay: ReplayResult,
    investigation_status: InvestigationStatus = "open",
    approval: RuleApproval | None = None,
    global_stop: bool = False,
    ai_verdicts: tuple[Verdict, Verdict] | None = None,
) -> DecisionRecord:
    """Single deterministic policy function for replay, review, and simulation.

    Guarantees:
    - Investigation status stays independent of rule recommendation (a strong
      alert can stay 'open' while its proposed rule is 'withheld').
    - Any failed replay gate withholds the rule even if two AI reviewers voted
      'alert'.
    - A global stop prevents simulation.
    - Changing evidence_version or rule_version invalidates prior approval.
    - Every decision is reconstructable with ai_verdicts=None (AI turned off).
    """
    failed: list[str] = list(replay.reasons)
    rule_recommendation: RuleRecommendation = "recommended" if replay.recommended else "withheld"

    if global_stop:
        failed.append("GLOBAL_STOP_ACTIVE")

    reviewer_action: str | None = None
    approval_valid = False
    if approval is not None:
        reviewer_action = f"approved_by:{approval.reviewer}"
        if (
            approval.incident_id == incident_id
            and approval.zone == zone
            and approval.rule_version == replay.rule_version
            and approval.evidence_version == evidence_version
        ):
            approval_valid = True
        else:
            failed.append("STALE_APPROVAL")

    # AI verdicts are advisory only and can never override a failed replay gate,
    # a global stop, or a missing/stale human approval.
    _ = ai_verdicts

    simulation_allowed = (
        rule_recommendation == "recommended"
        and not global_stop
        and approval_valid
        and investigation_status != "dismissed"
    )

    return DecisionRecord(
        incident_id=incident_id,
        zone=zone,
        rule_version=replay.rule_version,
        evidence_version=evidence_version,
        counts=dict(counts),
        failed_checks=tuple(failed),
        investigation_status=investigation_status,
        rule_recommendation=rule_recommendation,
        reviewer_action=reviewer_action,
        simulation_allowed=simulation_allowed,
    )
