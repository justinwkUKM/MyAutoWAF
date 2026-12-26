"""Stage 7: Dual-reviewer voting and strict citation-verified explanation guard."""

from __future__ import annotations

from dataclasses import dataclass
from typing import AbstractSet, Any, Literal, Mapping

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
class EvidenceRecord:
    """Authoritative evidence snapshot scoped to one zone, incident, and version."""

    evidence_id: str
    zone: str
    incident_id: str
    evidence_version: str
    claims: dict[str, int]


@dataclass(frozen=True)
class ExplanationResult:
    source: Literal["verified", "fallback"]
    text: str
    failed_checks: tuple[str, ...] = ()


def build_grounded_explanation(
    answer: Any,
    *,
    evidence: dict[str, int],
    zone: str,
    incident_id: str,
    evidence_version: str,
    evidence_records: Mapping[str, EvidenceRecord],
    cited_evidence_ids: AbstractSet[str] | None,
) -> ExplanationResult:
    """Render counts from authoritative evidence, requiring valid nonempty citations.

    Every cited ID must exist in evidence_records, belong to the exact
    (zone, incident_id, evidence_version), and support the claimed counts.
    Missing, empty, unrelated, or unsupported citations trigger fallback.
    """
    template_text = f"{evidence['errors']} errors in {evidence['requests']} requests"
    failed: list[str] = []

    if not validate_counts_answer(answer, evidence):
        failed.append("INVALID_COUNTS_SCHEMA")

    if cited_evidence_ids is None or len(cited_evidence_ids) == 0:
        failed.append("MISSING_CITATIONS")
    else:
        for cid in sorted(cited_evidence_ids):
            rec = evidence_records.get(cid)
            if rec is None:
                failed.append(f"UNKNOWN_CITATION:{cid}")
            elif (
                rec.zone != zone
                or rec.incident_id != incident_id
                or rec.evidence_version != evidence_version
            ):
                failed.append(f"UNRELATED_CITATION:{cid}")
            elif rec.claims != answer:
                failed.append(f"UNSUPPORTED_CLAIM:{cid}")

    if not failed:
        return ExplanationResult(source="verified", text=template_text, failed_checks=())
    return ExplanationResult(source="fallback", text=template_text, failed_checks=tuple(failed))
