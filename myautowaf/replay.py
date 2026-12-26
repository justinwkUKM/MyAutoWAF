"""Stage 4. Replay one rule against the seven complete UTC days before an incident."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable, Mapping

ALLOWED_RULE_FIELDS = ("method", "route", "asn", "ja4", "browser_family")
STEP = timedelta(minutes=10)
WEEK = timedelta(days=7)


def utc(value: datetime | str) -> datetime:
    stamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(stamp, datetime) or stamp.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return stamp.astimezone(UTC)


@dataclass(frozen=True)
class CandidateRule:
    name: str
    zone: str
    conditions: dict[str, Any]
    rule_version: str = "r1"

    def __post_init__(self):
        for key, value in self.conditions.items():
            if key not in ALLOWED_RULE_FIELDS or type(value) not in (str, int):
                raise ValueError(f"Unsupported condition: {key}")

    def matches(self, event: dict[str, Any]) -> bool:
        return event.get("zone") == self.zone and all(
            event.get(k) == v for k, v in self.conditions.items()
        )


@dataclass(frozen=True)
class HistoryCoverage:
    zone: str
    start_ts: datetime
    end_ts: datetime
    # One collector receipt per slot. None means absent, 0 means known empty.
    counts: tuple[int | None, ...]

    @property
    def missing_windows(self):
        return self.counts.count(None)

    @property
    def known_empty_windows(self):
        return self.counts.count(0)

    @property
    def days_with_traffic(self):
        return sum(
            any(self.counts[i : i + 144]) for i in range(0, len(self.counts), 144)
        )

    @property
    def is_complete(self):
        return (
            self.end_ts - self.start_ts == WEEK
            and self.start_ts
            == utc(self.start_ts).replace(hour=0, minute=0, second=0, microsecond=0)
            and len(self.counts) == 1008
            and all(type(n) is int and n >= 0 for n in self.counts)
            and self.days_with_traffic == 7
        )


def build_history_coverage(
    *,
    zone: str,
    start_ts: datetime,
    end_ts: datetime,
    window_counts: Mapping[datetime, int],
) -> HistoryCoverage:
    start, end = utc(start_ts), utc(end_ts)
    if end <= start:
        raise ValueError("end_ts must be after start_ts")
    counts = (
        tuple(window_counts.get(start + i * STEP) for i in range(1008))
        if end - start == WEEK
        else ()
    )
    return HistoryCoverage(zone, start, end, counts)


@dataclass(frozen=True)
class Case:
    zone: str
    incident_id: str
    evidence_version: str
    start: datetime
    end: datetime

    def __post_init__(self):
        if (
            not self.zone
            or not self.incident_id
            or not self.evidence_version
            or utc(self.start) >= utc(self.end)
        ):
            raise ValueError("Invalid incident scope")

    @property
    def history_end(self):
        return utc(self.start).replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class ReplayResult:
    case: Case
    rule_name: str
    rule_version: str
    conditions: tuple[tuple[str, str | int], ...]
    history_start: datetime | None
    history_end: datetime | None
    requests: int
    errors: int
    suspicious_hits: int
    suspicious_total: int
    benign_now_hits: int
    prior_hits: int
    prior_total: int
    verified_bot_hits: int
    reasons: tuple[str, ...]

    @property
    def recommended(self):
        return not self.reasons


def _history_matches(coverage, hist):
    counts = Counter()
    for event in hist:
        stamp = utc(event.get("ts"))
        if (
            event.get("zone") != coverage.zone
            or not coverage.start_ts <= stamp < coverage.end_ts
        ):
            return False
        counts[(stamp - coverage.start_ts) // STEP] += 1
    return all(counts[i] == n for i, n in enumerate(coverage.counts))


def replay_rule(
    rule: CandidateRule,
    *,
    case: Case,
    suspicious_events: Iterable[dict],
    benign_now_events: Iterable[dict],
    historical_events: Iterable[dict],
    coverage: HistoryCoverage | None,
) -> ReplayResult:
    """The collector and replay reader must agree before a rule can qualify."""
    susp, benign, hist = map(
        list, (suspicious_events, benign_now_events, historical_events)
    )
    current = susp + benign
    reasons = []
    if coverage is None:
        reasons.append("UNKNOWN_COVERAGE")
    elif coverage.zone != rule.zone:
        reasons.append("COVERAGE_ZONE_MISMATCH")
    elif not coverage.is_complete or coverage.end_ts != case.history_end:
        reasons.append("INCOMPLETE_HISTORY")
    else:
        try:
            if not _history_matches(coverage, hist):
                reasons.append("HISTORY_MISMATCH")
        except (ValueError, TypeError):
            reasons.append("INVALID_HISTORY_TIMESTAMP")
    try:
        if rule.zone != case.zone or any(
            e.get("zone") != case.zone or not case.start <= utc(e.get("ts")) < case.end
            for e in current
        ):
            reasons.append("CASE_MISMATCH")
    except (ValueError, TypeError):
        reasons.append("INVALID_CASE_TIMESTAMP")

    seen = set()
    for event in hist + current:
        key = (event.get("zone"), event.get("event_id"))
        if key[1] is None or key in seen:
            reasons.append("INVALID_EVENT_ID")
            break
        seen.add(key)
    hits, benign_hits, prior_hits = (
        sum(map(rule.matches, rows)) for rows in (susp, benign, hist)
    )
    bot_hits = sum(
        e.get("verified_bot") is True and rule.matches(e) for e in hist + current
    )
    if not susp or hits * 100 < len(susp) * 80:
        reasons.append("LOW_COVERAGE")
    if benign_hits:
        reasons.append("MATCHES_BENIGN_NOW")
    if bot_hits:
        reasons.append("MATCHES_VERIFIED_BOT")
    if prior_hits * 10000 > len(hist):
        reasons.append("HISTORICAL_IMPACT_TOO_HIGH")
    return ReplayResult(
        case,
        rule.name,
        rule.rule_version,
        tuple(sorted(rule.conditions.items())),
        coverage.start_ts if coverage else None,
        coverage.end_ts if coverage else None,
        len(current),
        sum(e["status"] >= 400 for e in current),
        hits,
        len(susp),
        benign_hits,
        prior_hits,
        len(hist),
        bot_hits,
        tuple(reasons),
    )
