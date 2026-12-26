"""One immutable replay, reviewer audit entry and policy decision per case."""

from dataclasses import dataclass
from typing import Literal

from myautowaf.explanations import Verdict
from myautowaf.replay import Case, ReplayResult
from myautowaf.review import AuditEntry

InvestigationStatus = Literal["open", "dismissed", "reopened"]


@dataclass(frozen=True)
class DecisionRecord:
    replay: ReplayResult
    review: AuditEntry | None
    failed_checks: tuple[str, ...]
    investigation_status: InvestigationStatus

    @property
    def rule_recommendation(self):
        return (
            "recommended"
            if self.replay.recommended and "STALE_REPLAY" not in self.failed_checks
            else "withheld"
        )

    @property
    def simulation_allowed(self):
        return (
            not self.failed_checks
            and self.replay.recommended
            and self.investigation_status in ("open", "reopened")
            and self.review is not None
            and self.review.action == "simulation_approved"
            and self.review.replay == self.replay
            and self.review.zone == self.replay.case.zone
            and self.review.incident_id == self.replay.case.incident_id
        )


def evaluate_policy(
    *,
    case: Case,
    replay: ReplayResult,
    approval: AuditEntry | None = None,
    investigation_status: InvestigationStatus = "open",
    global_stop: bool = False,
    ai_verdicts: tuple[Verdict, Verdict] | None = None,
) -> DecisionRecord:
    """AI is advisory. Only a matching, reviewed snapshot can enter the simulator."""
    failed = list(replay.reasons)
    if case != replay.case:
        failed.append("STALE_REPLAY")
    if global_stop:
        failed.append("GLOBAL_STOP_ACTIVE")
    if approval is not None and (
        approval.replay != replay
        or approval.zone != case.zone
        or approval.incident_id != case.incident_id
    ):
        failed.append("STALE_APPROVAL")
    return DecisionRecord(replay, approval, tuple(failed), investigation_status)
