"""Stage 5: Zone-scoped review permissions, append-only audit log, and idempotent alerts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from myautowaf.replay import ReplayResult

Action = Literal["acknowledged", "dismissed", "reopened", "simulation_approved"]


@dataclass(frozen=True)
class Reviewer:
    user_id: str
    readable_zones: frozenset[str]
    reviewable_zones: frozenset[str]


@dataclass(frozen=True)
class AuditEntry:
    submission_id: str
    incident_id: str
    zone: str
    reviewer: str
    ts: datetime
    action: Action
    reason: str
    replay: ReplayResult | None = None


@dataclass
class IncidentRecord:
    incident_id: str
    zone: str
    summary: str
    audit_log: list[AuditEntry] = field(default_factory=list)


class ReviewService:
    """Server-side zone access checks, append-only decisions, and idempotent notifications."""

    def __init__(self) -> None:
        self._incidents: dict[str, IncidentRecord] = {}
        self._seen_submissions: dict[str, AuditEntry] = {}
        self._delivered_notifications: set[tuple[str, str, str, str]] = set()
        self.denied_access_events: list[tuple[str, str, str]] = []

    def add_incident(self, record: IncidentRecord) -> None:
        self._incidents[record.incident_id] = record

    def get_incident(self, reviewer: Reviewer, incident_id: str) -> IncidentRecord:
        record = self._incidents[incident_id]
        if record.zone not in reviewer.readable_zones:
            self.denied_access_events.append((reviewer.user_id, incident_id, "read"))
            raise PermissionError("Access denied")
        return record

    def submit_review(
        self,
        reviewer: Reviewer,
        *,
        submission_id: str,
        incident_id: str,
        ts: datetime,
        action: Action,
        reason: str,
        replay: ReplayResult | None = None,
    ) -> AuditEntry:
        record = self._incidents[incident_id]
        if record.zone not in reviewer.reviewable_zones:
            self.denied_access_events.append((reviewer.user_id, incident_id, "review"))
            raise PermissionError("Review permission required")

        if action == "simulation_approved" and (
            replay is None or not replay.recommended
        ):
            raise ValueError("Approval requires a passing replay")
        if replay is not None and (
            replay.case.zone != record.zone
            or replay.case.incident_id != incident_id
            or ts < replay.case.end
        ):
            raise ValueError("Replay does not belong to this review")

        entry = AuditEntry(
            submission_id=submission_id,
            incident_id=incident_id,
            zone=record.zone,
            reviewer=reviewer.user_id,
            ts=ts,
            action=action,
            reason=reason,
            replay=replay,
        )
        previous = self._seen_submissions.get(submission_id)
        if previous is not None:
            if previous != entry:
                raise ValueError("Conflicting submission ID")
            return previous
        record.audit_log.append(entry)
        self._seen_submissions[submission_id] = entry
        return entry

    def send_notification(
        self,
        *,
        zone: str,
        incident_id: str,
        notification_type: str,
        destination: str,
    ) -> bool:
        """Deliver once per (zone, incident_id, notification_type, destination)."""
        key = (zone, incident_id, notification_type, destination)
        if key in self._delivered_notifications:
            return False
        self._delivered_notifications.add(key)
        return True
