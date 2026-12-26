"""Lesson 10: Expiring, corroborated cross-incident links that survive restarts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class IncidentSummary:
    incident_id: str
    zone: str
    fingerprint: str | None
    anomalous_routes: frozenset[str]
    dominant_error_class: str | None


@dataclass(frozen=True)
class IncidentLink:
    from_incident_id: str
    to_incident_id: str
    zone: str
    source: str
    supporting_observations: tuple[str, ...]
    created_at: str
    expires_at: str
    reason: str


class IncidentLinkStore:
    """Persistent store for expiring same-zone incident links."""

    def __init__(self) -> None:
        self._links: list[IncidentLink] = []

    def link_if_corroborated(
        self,
        first: IncidentSummary,
        second: IncidentSummary,
        *,
        now: datetime,
        ttl_hours: int = 6,
    ) -> IncidentLink | None:
        if first.zone != second.zone or first.incident_id == second.incident_id:
            return None
        shared_routes = sorted(
            (first.anomalous_routes & second.anomalous_routes) - {"/unmatched"}
        )
        same_err = (
            first.dominant_error_class is not None
            and first.dominant_error_class == second.dominant_error_class
        )
        # Require behavioral corroboration beyond a shared fingerprint alone.
        if len(shared_routes) < 2 or not same_err:
            return None

        link = IncidentLink(
            from_incident_id=first.incident_id,
            to_incident_id=second.incident_id,
            zone=first.zone,
            source="corroborated_route_error_overlap",
            supporting_observations=tuple(shared_routes),
            created_at=now.isoformat(),
            expires_at=(now + timedelta(hours=ttl_hours)).isoformat(),
            reason=f"{len(shared_routes)} shared anomalous routes + {first.dominant_error_class}",
        )
        for previous in self.active_links(zone=first.zone, at_ts=now):
            if {previous.from_incident_id, previous.to_incident_id} == {
                first.incident_id,
                second.incident_id,
            }:
                return previous
        self._links.append(link)
        return link

    def active_links(self, *, zone: str, at_ts: datetime) -> list[IncidentLink]:
        return [
            lk
            for lk in self._links
            if lk.zone == zone
            and datetime.fromisoformat(lk.created_at)
            <= at_ts
            < datetime.fromisoformat(lk.expires_at)
        ]

    def snapshot(self) -> list[dict]:
        return [vars(lk).copy() for lk in self._links]

    @classmethod
    def restore(cls, rows: list[dict]) -> "IncidentLinkStore":
        store = cls()
        store._links = [
            IncidentLink(
                from_incident_id=r["from_incident_id"],
                to_incident_id=r["to_incident_id"],
                zone=r["zone"],
                source=r["source"],
                supporting_observations=tuple(r["supporting_observations"]),
                created_at=r["created_at"],
                expires_at=r["expires_at"],
                reason=r["reason"],
            )
            for r in rows
        ]
        return store
