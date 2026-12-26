"""Lesson 12: Deterministic percentile calculation and 4-configuration benchmark selector."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


def percentile_ms(samples: Sequence[float], p: int) -> float | None:
    """Deterministic nearest-rank percentile on fixed latency samples (ms)."""
    if not samples:
        return None
    if not (1 <= p <= 100):
        raise ValueError("p must be in 1..100")
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, (len(ordered) * p + 99) // 100 - 1))
    return float(ordered[idx])


@dataclass(frozen=True)
class BenchmarkRow:
    name: str
    complexity_rank: int  # 1=stateless, 2=stateful, 3=stateful+ranking, 4=ranking+ai_review
    incident_recall: float
    campaign_recall: float
    false_alerts_per_day: float
    legitimate_journeys_affected: int
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    investigation_ms: float | None
    model_calls: int
    unsupported_explanations: int
    safety_gate_overrides: int


def select_best_config(rows: Sequence[BenchmarkRow]) -> BenchmarkRow:
    """Pick the highest-performing configuration with zero safety-gate overrides.

    Tie-breaks strictly in favor of lower complexity_rank (simpler setup wins
    when an added component adds no measurable recall or false-alert benefit).
    """
    eligible = [r for r in rows if r.safety_gate_overrides == 0 and r.legitimate_journeys_affected == 0]
    if not eligible:
        raise ValueError("No eligible configuration with zero safety-gate overrides")
    return max(
        eligible,
        key=lambda r: (
            r.incident_recall,
            r.campaign_recall,
            -r.false_alerts_per_day,
            -r.complexity_rank,
        ),
    )
