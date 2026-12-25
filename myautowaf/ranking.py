"""Stage 6: Ranking evaluation under fixed review budgets and chronological splits."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import AbstractSet, Sequence


@dataclass(frozen=True)
class RankingMetrics:
    budget: int
    reviewed: int
    correct: int
    actual_total: int
    precision: float | None
    recall: float | None


def evaluate_ranking(
    ranking: Sequence[str],
    actual_incidents: AbstractSet[str],
    *,
    budget: int,
) -> RankingMetrics:
    """Compute precision and recall at a fixed review budget without zero-division errors."""
    reviewed_set = set(ranking[:budget])
    correct_set = reviewed_set & actual_incidents
    precision = len(correct_set) / len(reviewed_set) if reviewed_set else None
    recall = len(correct_set) / len(actual_incidents) if actual_incidents else None
    return RankingMetrics(
        budget=budget,
        reviewed=len(reviewed_set),
        correct=len(correct_set),
        actual_total=len(actual_incidents),
        precision=precision,
        recall=recall,
    )


@dataclass(frozen=True)
class IncidentSpan:
    incident_id: str
    start_ts: datetime
    end_ts: datetime


@dataclass(frozen=True)
class SplitResult:
    train: tuple[str, ...]
    validation: tuple[str, ...]
    test: tuple[str, ...]
    quarantined: tuple[str, ...]


def chronological_split(
    incidents: Sequence[IncidentSpan],
    *,
    val_start: datetime,
    test_start: datetime,
) -> SplitResult:
    """Split incidents chronologically and quarantine any that cross a split boundary."""
    train: list[str] = []
    val: list[str] = []
    test: list[str] = []
    quarantined: list[str] = []

    for inc in sorted(incidents, key=lambda i: (i.start_ts, i.incident_id)):
        if inc.end_ts <= val_start:
            train.append(inc.incident_id)
        elif inc.start_ts >= val_start and inc.end_ts <= test_start:
            val.append(inc.incident_id)
        elif inc.start_ts >= test_start:
            test.append(inc.incident_id)
        else:
            quarantined.append(inc.incident_id)

    return SplitResult(
        train=tuple(train),
        validation=tuple(val),
        test=tuple(test),
        quarantined=tuple(quarantined),
    )
