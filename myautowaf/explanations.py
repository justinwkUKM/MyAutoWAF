"""Stage 7: Dual-reviewer voting and strict evidence-grounded explanation validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import AbstractSet, Any, Literal

Verdict = Literal["alert", "benign", "abstain"]
RouteDecision = Literal["explain", "record_benign", "escalate_human"]


def route_dual_review(verdict_a: Verdict, verdict_b: Verdict) -> RouteDecision:
    """Route nine ordered pairs of (alert, benign, abstain) verdicts.

    Only unanimous alert ('explain') and unanimous benign ('record_benign')
    bypass escalation. All six disagreements and double abstention escalate.
    """
    if verdict_a == "alert" and verdict_b == "alert":
        return "explain"
    if verdict_a == "benign" and verdict_b == "benign":
        return "record_benign"
    return "escalate_human"


def validate_counts_answer(answer: Any, evidence: dict[str, int]) -> bool:
    """Strictly validate exact keys, non-bool integer types, bounds, and exact values."""
    if not isinstance(answer, dict):
        return False
    if answer.keys() != evidence.keys():
        return False
    if not all(type(v) is int and v >= 0 for v in answer.values()):
        return False
    if "errors" in answer and "requests" in answer and answer["errors"] > answer["requests"]:
        return False
    return answer == evidence


@dataclass(frozen=True)
class ExplanationResult:
    source: Literal["verified", "fallback"]
    text: str


def build_grounded_explanation(
    answer: Any,
    *,
    evidence: dict[str, int],
    valid_evidence_ids: AbstractSet[str],
    cited_evidence_ids: AbstractSet[str] | None = None,
) -> ExplanationResult:
    """Render counts from authoritative evidence, falling back if validation fails."""
    fallback_text = f"{evidence['errors']} errors in {evidence['requests']} requests"
    ids_ok = cited_evidence_ids is None or cited_evidence_ids.issubset(valid_evidence_ids)
    if ids_ok and validate_counts_answer(answer, evidence):
        return ExplanationResult(source="verified", text=fallback_text)
    return ExplanationResult(source="fallback", text=fallback_text)
