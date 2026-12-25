"""Stage 3: Boundary-safe detector and 30-minute incident grouper."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Sequence

Decision = Literal["REVIEW", "QUIET", "INCOMPLETE", "NEEDS_BASELINE"]


def evaluate_window(
    baseline: float | None,
    total: int | None,
    errors: int | None,
    *,
    complete: bool = True,
    volume_multiplier: float = 3.0,
    min_error_rate: float = 0.5,
) -> Decision:
    """Evaluate one window with explicit guards for missing, empty, and zero-baseline cases."""
    if not complete or total is None or errors is None:
        return "INCOMPLETE"
    if total == 0:
        return "QUIET"
    if baseline is None or baseline <= 0:
        return "NEEDS_BASELINE"
    if total >= volume_multiplier * baseline and (errors / total) >= min_error_rate:
        return "REVIEW"
    return "QUIET"


@dataclass(frozen=True)
class Candidate:
    zone: str
    pattern: str
    window_start: datetime
    group_key: str | None
    anomalous_pairs: frozenset[tuple[str, str]] = frozenset()
    dominant_error_class: str | None = None


@dataclass
class Incident:
    zone: str
    pattern: str
    candidates: list[Candidate] = field(default_factory=list)
    merge_reasons: list[str] = field(default_factory=list)


def group_candidates(
    candidates: Sequence[Candidate],
    *,
    window_minutes: int = 10,
    max_windows: int = 3,
) -> list[Incident]:
    """Group consecutive candidates into incidents of at most 30 minutes (3 windows).

    Rules from Stage 3:
    - Same zone and pattern only.
    - Strictly consecutive windows (no gaps) and max_windows cap (3).
    - Known matching group_key merges directly.
    - Changed or unknown group_key requires >=2 shared anomalous (method, route)
      pairs (excluding '/unmatched') and the same dominant error class.
    """
    ordered = sorted(candidates, key=lambda c: (c.zone, c.pattern, c.window_start))
    incidents: list[Incident] = []
    step = timedelta(minutes=window_minutes)

    for cand in ordered:
        merged = False
        if incidents:
            current = incidents[-1]
            prev = current.candidates[-1]
            same_scope = current.zone == cand.zone and current.pattern == cand.pattern
            consecutive = cand.window_start - prev.window_start == step
            under_cap = len(current.candidates) < max_windows

            if same_scope and consecutive and under_cap:
                if prev.group_key is not None and cand.group_key == prev.group_key:
                    current.candidates.append(cand)
                    current.merge_reasons.append("matching_group_key")
                    merged = True
                else:
                    prev_pairs = {p for p in prev.anomalous_pairs if p[1] != "/unmatched"}
                    cand_pairs = {p for p in cand.anomalous_pairs if p[1] != "/unmatched"}
                    shared = prev_pairs & cand_pairs
                    same_err = (
                        prev.dominant_error_class is not None
                        and prev.dominant_error_class == cand.dominant_error_class
                    )
                    if len(shared) >= 2 and same_err:
                        current.candidates.append(cand)
                        current.merge_reasons.append("overlap_and_error_class")
                        merged = True

        if not merged:
            incidents.append(Incident(zone=cand.zone, pattern=cand.pattern, candidates=[cand]))

    return incidents
