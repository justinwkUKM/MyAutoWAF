"""Stage 4: Multi-attribute rule replay with enforceable 7-day coverage & exact safety gates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Literal, Mapping

ALLOWED_RULE_FIELDS = ("method", "route", "asn", "ja4", "browser_family")
WindowStatus = Literal["complete", "empty", "missing"]


@dataclass(frozen=True)
class CandidateRule:
    name: str
    zone: str
    conditions: dict[str, Any]
    rule_version: str = "r1"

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
class HistoryCoverage:
    """Explicit ingestion & window completeness record for a zone's replay interval."""

    zone: str
    start_ts: datetime
    end_ts: datetime
    expected_windows: int
    complete_windows: int
    known_empty_windows: int
    missing_windows: int
    days_with_traffic: int
    required_days: int = 7

    @property
    def is_complete(self) -> bool:
        observed = self.complete_windows + self.known_empty_windows
        return (
            self.expected_windows > 0
            and self.missing_windows == 0
            and observed == self.expected_windows
            and self.days_with_traffic >= self.required_days
        )


def build_history_coverage(
    *,
    zone: str,
    start_ts: datetime,
    end_ts: datetime,
    window_statuses: Mapping[datetime, WindowStatus],
    window_minutes: int = 10,
    required_days: int = 7,
) -> HistoryCoverage:
    """Derive a HistoryCoverage record from ingestion/window completeness records.

    Distinguishes:
    - 'complete': collector healthy and >= 1 event observed in that window
    - 'empty':    collector healthy and 0 events observed (known empty window)
    - 'missing':  collector outage, dropped events, or absent window record
    """
    if end_ts <= start_ts:
        raise ValueError("end_ts must be after start_ts")

    step = timedelta(minutes=window_minutes)
    expected = 0
    complete = 0
    known_empty = 0
    missing = 0
    active_days: set[Any] = set()

    cur = start_ts
    while cur < end_ts:
        expected += 1
        status = window_statuses.get(cur, "missing")
        if status == "complete":
            complete += 1
            active_days.add(cur.date())
        elif status == "empty":
            known_empty += 1
        else:
            missing += 1
        cur += step

    return HistoryCoverage(
        zone=zone,
        start_ts=start_ts,
        end_ts=end_ts,
        expected_windows=expected,
        complete_windows=complete,
        known_empty_windows=known_empty,
        missing_windows=missing,
        days_with_traffic=len(active_days),
        required_days=required_days,
    )


@dataclass(frozen=True)
class ReplayResult:
    rule_name: str
    rule_version: str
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
    coverage: HistoryCoverage | None,
) -> ReplayResult:
    """Evaluate a candidate rule against current and 7-day historical traffic.

    Requires an explicit HistoryCoverage record (no fail-open True default):
    - coverage must be present, match rule.zone, have 0 missing windows, and
      have traffic on all required days (default 7).
    - coverage >= 80%      => suspicious_hits * 100 >= suspicious_total * 80
    - historical <= 0.01%  => prior_hits * 10000 <= prior_total
    - zero benign matches in current window
    - zero verified-bot matches across current and historical traffic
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
    if coverage is None:
        reasons.append("UNKNOWN_COVERAGE")
    elif coverage.zone != rule.zone:
        reasons.append("COVERAGE_ZONE_MISMATCH")
    elif not coverage.is_complete or len(hist) == 0:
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
        rule_version=rule.rule_version,
        suspicious_hits=susp_hits,
        suspicious_total=len(susp),
        benign_now_hits=benign_hits,
        prior_hits=prior_hits,
        prior_total=len(hist),
        verified_bot_hits=verified_bot_hits,
        recommended=len(reasons) == 0,
        reasons=tuple(reasons),
    )
