"""Lesson 13. Save a reviewed synthetic case, then verify it in a fresh process."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import timedelta
from itertools import combinations
from pathlib import Path

from myautowaf.lab import Dataset, explain, queue
from myautowaf.links import IncidentLinkStore
from myautowaf.policy import evaluate_policy
from myautowaf.replay import utc
from myautowaf.review import IncidentRecord, Reviewer, ReviewService
from myautowaf.simulator import OfflineRuleSimulator


def plain(value):
    return json.loads(json.dumps(value, default=str))


def linked_case(data, config, budget):
    alerts, _ = data.detect(config)
    selected = queue(alerts, config, budget)
    for first, second in combinations(alerts, 2):
        if first not in selected or first.case.end != second.case.start:
            continue
        links = IncidentLinkStore()
        link = links.link_if_corroborated(
            first.summary, second.summary, now=second.case.end
        )
        if link:
            return first, second, links
    raise ValueError(
        "No reviewed incident has a corroborated continuation. Check the fixture and budget."
    )


def assemble(folder: Path, scorecard: Path, broad: bool, online: bool):
    scores = json.loads(scorecard.read_text())
    config = scores["selected"]
    if config != scores["validation"]["winner"]:
        raise ValueError("Selection differs from validation")
    score = next(r for r in scores["test"]["rows"] if r["name"] == config)
    data = Dataset(folder)
    first, second, links = linked_case(data, config, scores["test"]["budget"])
    case = first.case
    rule, replay = data.replay(first, broad)
    report = data.investigate(first, replay)
    explanation = explain(replay, online)
    # The first incident is replayed on its own evidence. Its link becomes
    # available only after the continuation closes.
    reviewer = Reviewer("lab-reviewer", frozenset({case.zone}), frozenset({case.zone}))
    svc = ReviewService()
    record = IncidentRecord(case.incident_id, case.zone, explanation.text)
    svc.add_incident(record)
    action = "simulation_approved" if replay.recommended else "acknowledged"
    review = svc.submit_review(
        reviewer,
        submission_id="review-1",
        incident_id=case.incident_id,
        ts=second.case.end,
        action=action,
        reason="Lab replay passed" if replay.recommended else ", ".join(replay.reasons),
        replay=replay,
    )
    decision = evaluate_policy(case=case, replay=replay, approval=review)
    sim = OfflineRuleSimulator()
    outcome = sim.activate(
        transition_id="attempt-1", decision=decision, start_minute=0, expiry_minute=20
    )
    if decision.simulation_allowed:
        if outcome != "activated" or not sim.is_active(rule.name, 11):
            raise ValueError("Expected an active approved simulation")
        sim.rollback(
            transition_id="rollback-1",
            rule_id=rule.name,
            minute=12,
            reason="Lab rollback drill",
        )
    elif outcome != "blocked_policy" or sim.rules:
        raise ValueError("Withheld rule reached the simulator")
    result = plain(
        {
            "configuration": config,
            "score": score,
            "timeline": [asdict(a.case) for a in (first, second)],
            "baselines": [a.baselines for a in (first, second)],
            "links": links.snapshot(),
            "investigation": asdict(report),
            "decision": asdict(decision),
            "recommendation": decision.rule_recommendation,
            "explanation": explanation.text,
            "source": explanation.source,
            "simulation": sim.snapshot(),
        }
    )
    return result


def run(folder: Path, scorecard: Path, broad: bool, verify: bool):
    path = folder / ("withheld.json" if broad else "case.json")
    if not verify:
        case = assemble(folder, scorecard, broad, online=True)
        path.write_text(json.dumps(case, indent=2) + "\n")
        return case

    saved = json.loads(path.read_text())
    restored = OfflineRuleSimulator.restore(saved["simulation"])
    links = IncidentLinkStore.restore(saved["links"])
    current = assemble(folder, scorecard, broad, online=False)
    if current["source"] != "fallback" or saved["source"] != "verified":
        raise ValueError("Expected a verified explanation followed by offline fallback")
    if dict(current, source=saved["source"]) != saved:
        raise ValueError(
            "Saved evidence, decision or simulation differs from offline replay"
        )

    when = utc(saved["timeline"][1]["end"]) + timedelta(minutes=14)
    if len(links.active_links(zone=saved["timeline"][0]["zone"], at_ts=when)) != 1:
        raise ValueError("Expected exactly one active link after restart")
    name = saved["decision"]["replay"]["rule_name"]
    if restored.is_active(name, 14) or restored.is_active(name, 11) != (
        saved["recommendation"] == "recommended"
    ):
        raise ValueError("Incorrect rule state after restart")
    if saved["recommendation"] == "recommended":
        if restored.rollback(
            transition_id="rollback-1", rule_id=name, minute=12, reason="retry"
        ):
            raise ValueError("Duplicate rollback after restart")
    elif restored.rules:
        raise ValueError("Withheld rule persisted")
    return current


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("save", "verify"))
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--scorecard", type=Path, default=Path("generated/benchmark/scorecard.json")
    )
    parser.add_argument("--broad", action="store_true")
    args = parser.parse_args()
    result = run(args.folder, args.scorecard, args.broad, args.action == "verify")
    print(
        args.action,
        result["configuration"],
        result["recommendation"],
        result["source"],
        result["explanation"],
    )
    print("Simulation:", [r["event"] for r in result["simulation"]["log"]])
