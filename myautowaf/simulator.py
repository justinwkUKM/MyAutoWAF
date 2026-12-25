"""Stage 8: Offline temporary-rule simulator with expiry, rollback, cap, and persistent stop."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SimulatedRule:
    rule_id: str
    zone: str
    start_minute: int
    expiry_minute: int
    retired_at_minute: int | None = None
    retire_reason: str | None = None


class OfflineRuleSimulator:
    """Reproducible offline simulator driven by an explicit event log.

    Intervals are half-open [start_minute, expiry_minute).
    State can be serialized and restored across restarts without resurrecting
    retired rules or forgetting a global stop.
    """

    def __init__(self, *, max_active_per_zone: int = 1) -> None:
        self.max_active_per_zone = max_active_per_zone
        self.global_stopped_at: int | None = None
        self.rules: dict[str, SimulatedRule] = {}
        self.log: list[dict] = []
        self._seen_transition_ids: set[str] = set()

    def is_active(self, rule_id: str, minute: int, *, history_complete: bool = True) -> bool:
        if not history_complete:
            return False
        if self.global_stopped_at is not None and minute >= self.global_stopped_at:
            return False
        rule = self.rules.get(rule_id)
        if rule is None:
            return False
        if not (rule.start_minute <= minute < rule.expiry_minute):
            return False
        if rule.retired_at_minute is not None and minute >= rule.retired_at_minute:
            return False
        return True

    def active_rules_for_zone(self, zone: str, minute: int) -> list[SimulatedRule]:
        return [
            r
            for r in self.rules.values()
            if r.zone == zone and self.is_active(r.rule_id, minute)
        ]

    def activate(
        self,
        *,
        transition_id: str,
        rule_id: str,
        zone: str,
        start_minute: int,
        expiry_minute: int,
        history_complete: bool = True,
    ) -> Literal["activated", "deferred_capacity", "blocked_stop", "blocked_incomplete", "duplicate"]:
        if transition_id in self._seen_transition_ids:
            return "duplicate"
        self._seen_transition_ids.add(transition_id)

        if not history_complete:
            self.log.append({"transition_id": transition_id, "event": "blocked_incomplete", "rule_id": rule_id})
            return "blocked_incomplete"
        if self.global_stopped_at is not None and start_minute >= self.global_stopped_at:
            self.log.append({"transition_id": transition_id, "event": "blocked_stop", "rule_id": rule_id})
            return "blocked_stop"
        if len(self.active_rules_for_zone(zone, start_minute)) >= self.max_active_per_zone:
            self.log.append({"transition_id": transition_id, "event": "deferred_capacity", "rule_id": rule_id})
            return "deferred_capacity"

        self.rules[rule_id] = SimulatedRule(
            rule_id=rule_id,
            zone=zone,
            start_minute=start_minute,
            expiry_minute=expiry_minute,
        )
        self.log.append({"transition_id": transition_id, "event": "activated", "rule_id": rule_id, "minute": start_minute})
        return "activated"

    def rollback(self, *, transition_id: str, rule_id: str, minute: int, reason: str) -> bool:
        if transition_id in self._seen_transition_ids:
            return False
        self._seen_transition_ids.add(transition_id)
        rule = self.rules[rule_id]
        if rule.retired_at_minute is None or minute < rule.retired_at_minute:
            self.rules[rule_id] = SimulatedRule(
                rule_id=rule.rule_id,
                zone=rule.zone,
                start_minute=rule.start_minute,
                expiry_minute=rule.expiry_minute,
                retired_at_minute=minute,
                retire_reason=reason,
            )
        self.log.append({"transition_id": transition_id, "event": "rollback", "rule_id": rule_id, "minute": minute, "reason": reason})
        return True

    def trigger_global_stop(self, *, transition_id: str, minute: int, reason: str = "manual_stop") -> None:
        if transition_id in self._seen_transition_ids:
            return
        self._seen_transition_ids.add(transition_id)
        self.global_stopped_at = minute
        for rule_id, rule in list(self.rules.items()):
            if rule.retired_at_minute is None:
                self.rules[rule_id] = SimulatedRule(
                    rule_id=rule.rule_id,
                    zone=rule.zone,
                    start_minute=rule.start_minute,
                    expiry_minute=rule.expiry_minute,
                    retired_at_minute=minute,
                    retire_reason=reason,
                )
        self.log.append({"transition_id": transition_id, "event": "global_stop", "minute": minute, "reason": reason})

    def clear_global_stop(self, *, transition_id: str, minute: int) -> None:
        """Resetting the stop switch allows new rules but never resurrects retired ones."""
        if transition_id in self._seen_transition_ids:
            return
        self._seen_transition_ids.add(transition_id)
        self.global_stopped_at = None
        self.log.append({"transition_id": transition_id, "event": "clear_stop", "minute": minute})

    def snapshot(self) -> dict:
        return {
            "max_active_per_zone": self.max_active_per_zone,
            "global_stopped_at": self.global_stopped_at,
            "rules": {k: vars(v) for k, v in self.rules.items()},
            "log": list(self.log),
            "seen_transition_ids": sorted(self._seen_transition_ids),
        }

    @classmethod
    def restore(cls, data: dict) -> "OfflineRuleSimulator":
        sim = cls(max_active_per_zone=data["max_active_per_zone"])
        sim.global_stopped_at = data["global_stopped_at"]
        sim.rules = {k: SimulatedRule(**v) for k, v in data["rules"].items()}
        sim.log = list(data["log"])
        sim._seen_transition_ids = set(data["seen_transition_ids"])
        return sim
