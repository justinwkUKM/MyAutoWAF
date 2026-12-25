"""Stage 4: Multi-attribute rule replay with exact safety gates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

ALLOWED_RULE_FIELDS = ("method", "route", "asn", "ja4", "browser_family")


@dataclass(frozen=True)
class CandidateRule:
    name: str
    zone: str
    conditions: dict[str, Any]

    def matches(self, event: dict[str, Any]) -> bool:
        if event.get("zone") != self.zone:
            return False
        for field_name, expected in self.conditions.items():
            if field_name not in ALLOWED_RULE_FIELDS:
                raise ValueError(f"Unsupported rule field: {field_name}")
            if event.get(field_name) != expected:
                return False
        return True


@dataclass(frozen=True)
class ReplayResult:
    rule_name: str
    suspicious_hits: int
    suspicious_total: int
    benign_now_hits: int
    prior_hits: int
    prior_total: int
    verified_bot_hits: int
    recommended: bool
    reasons: tuple[str, ...]


def replay_rule(
    rule: CandidateRule,
    *,
    suspicious_events: Iterable[dict[str, Any]],
    benign_now_events: Iterable[dict[str, Any]],
    historical_events: Iterable[dict[str, Any]],
    history_complete: bool = True,
) -> ReplayResult:
    """Evaluate a candidate rule against current and 7-day historical traffic.

    Uses exact integer comparisons before any display rounding:
    - coverage >= 80%  => suspicious_hits * 100 >= suspicious_total * 80
    - historical <= 0.01% => prior_hits * 10000 <= prior_total
    - zero benign matches in current window
    - zero verified-bot matches across current and historical traffic
    - complete, nonempty historical dataset
    """
    susp = list(suspicious_events)
    benign = list(benign_now_events)
    hist = list(historical_events)

    susp_hits = sum(1 for e in susp if rule.matches(e))
    benign_hits = sum(1 for e in benign if rule.matches(e))
    prior_hits = sum(1 for e in hist if rule.matches(e))
    verified_bot_hits = sum(
        1 for e in (*susp, *benign, *hist) if e.get("verified_bot") is True and rule.matches(e)
    )

    reasons: list[str] = []
    if not history_complete or len(hist) == 0:
        reasons.append("INCOMPLETE_HISTORY")
    if len(susp) == 0 or susp_hits * 100 < len(susp) * 80:
        reasons.append("LOW_COVERAGE")
    if benign_hits > 0:
        reasons.append("MATCHES_BENIGN_NOW")
    if verified_bot_hits > 0:
        reasons.append("MATCHES_VERIFIED_BOT")
    if len(hist) > 0 and prior_hits * 10000 > len(hist):
        reasons.append("HISTORICAL_IMPACT_TOO_HIGH")

    return ReplayResult(
        rule_name=rule.name,
        suspicious_hits=susp_hits,
        suspicious_total=len(susp),
        benign_now_hits=benign_hits,
        prior_hits=prior_hits,
        prior_total=len(hist),
        verified_bot_hits=verified_bot_hits,
        recommended=len(reasons) == 0,
        reasons=tuple(reasons),
    )
