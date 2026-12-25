"""Stage 2: Half-open UTC windowing and median/MAD baselines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Iterable, Sequence


def floor_to_window(ts: datetime, minutes: int = 10) -> datetime:
    """Assign a timestamp to its half-open [start, end) UTC bucket."""
    utc = ts.astimezone(timezone.utc)
    floored_minute = (utc.minute // minutes) * minutes
    return utc.replace(minute=floored_minute, second=0, microsecond=0)


@dataclass(frozen=True)
class Baseline:
    samples: int
    median_value: float | None
    mad: float | None
    sufficient: bool


def compute_baseline(
    historical_counts: Sequence[int | None],
    *,
    min_complete_samples: int = 5,
) -> Baseline:
    """Compute median and MAD from complete historical observations only.

    Missing/incomplete windows are represented as None and excluded rather
    than treated as zero traffic.
    """
    complete = [c for c in historical_counts if c is not None]
    if len(complete) < min_complete_samples:
        return Baseline(samples=len(complete), median_value=None, mad=None, sufficient=False)

    med = float(median(complete))
    deviations = [abs(c - med) for c in complete]
    mad = float(median(deviations))
    return Baseline(samples=len(complete), median_value=med, mad=mad, sufficient=True)


def bucket_events(
    events: Iterable[dict],
    *,
    minutes: int = 10,
) -> dict[tuple[str, datetime], tuple[int, int]]:
    """Aggregate events into (zone, window_start) -> (total_requests, errors)."""
    counts: dict[tuple[str, datetime], list[int]] = {}
    for ev in events:
        ts = ev["ts"]
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00")) if isinstance(ts, str) else ts
        bucket = floor_to_window(dt, minutes=minutes)
        key = (ev["zone"], bucket)
        entry = counts.setdefault(key, [0, 0])
        entry[0] += 1
        if ev["status"] >= 400:
            entry[1] += 1
    return {k: (v[0], v[1]) for k, v in sorted(counts.items())}


def window_bounds(start: datetime, minutes: int = 10) -> tuple[datetime, datetime]:
    return start, start + timedelta(minutes=minutes)
