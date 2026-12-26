"""Offline release checks. No containers, network, model or timing thresholds."""

import json
import subprocess
import sys

import pytest

from myautowaf.benchmark import benchmark, scorecard
from myautowaf.capstone import run
from myautowaf.lab import Dataset
from scripts.generate_traffic import generate_dataset


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory):
    folder = tmp_path_factory.mktemp("course")
    generate_dataset(8, 42, folder)
    sample = folder / "benchmark"
    generate_dataset(21, 42, sample)
    scores = scorecard(Dataset(sample))
    file = sample / "scorecard.json"
    file.write_text(json.dumps(scores))
    return folder, file


def test_full_scorecard(fixtures):
    _, file = fixtures
    scores = json.loads(file.read_text())
    assert scores["validation"]["end"] == scores["test"]["test_start"]
    assert scores["selected"] == scores["validation"]["winner"] == "stateful+ranking"
    rows = scores["test"]["rows"]
    assert [r["incident_hits"] for r in rows] == [4, 4, 6, 6]
    assert [r["false_alerts"] for r in rows] == [0, 2, 0, 0]
    assert len({r["samples"] for r in rows}) == 1
    for row in rows:
        assert row["safety_gate_overrides"] == 0 and row["incidents"] == 8
        assert row["reviews"] <= 7 * 3
        assert row["p50_ms"] <= row["p95_ms"] <= row["p99_ms"]
        assert len(row["first_alert_seconds"]) == row["incident_hits"]
    assert rows[3]["model_calls"] == 18 and rows[2]["model_calls"] == 0


def test_evaluation_responds_to_budget_and_observations(fixtures):
    folder, _ = fixtures
    data = Dataset(folder)
    assert benchmark(data, budget=1)["rows"][2]["incident_hits"] == 1
    # Keep labels fixed but remove the anomaly signal from the observed responses.
    for (zone, t), events in data.windows.items():
        if t >= data.test_start:
            for event in events:
                event["status"] = 200
    assert benchmark(data)["rows"][2]["incident_hits"] == 0


@pytest.mark.parametrize("broad", [False, True])
def test_capstone_save_restore_in_separate_processes(fixtures, broad):
    folder, scores = fixtures
    for action in ("save", "verify"):
        output = subprocess.check_output(
            [
                sys.executable,
                "-m",
                "myautowaf.capstone",
                action,
                str(folder),
                "--scorecard",
                str(scores),
                *(["--broad"] if broad else []),
            ],
            text=True,
        )
        assert ("verified" if action == "save" else "fallback") in output
    case = json.loads((folder / ("withheld.json" if broad else "case.json")).read_text())
    assert len(case["links"]) == 1 and len(case["timeline"]) == 2
    assert case["investigation"]["available_records"] == ["rel-shop-d8"]
    assert case["investigation"]["plausible_causes"] == []
    replay = case["decision"]["replay"]
    assert (replay["requests"], replay["errors"]) == (354, 246)
    assert case["decision"]["review"]["replay"] == replay
    if broad:
        assert replay["benign_now_hits"] == 69 and replay["prior_hits"] == 20128
        assert case["recommendation"] == "withheld"
        assert case["simulation"]["rules"] == {}
    else:
        assert replay["prior_hits"] == 0 and replay["suspicious_hits"] == 285
        assert case["recommendation"] == "recommended"
        assert case["simulation"]["rules"][replay["rule_name"]]["retired_at_minute"] == 12


def test_capstone_detects_edited_snapshot(fixtures, tmp_path):
    folder, scores = fixtures
    for name in ("events", "windows", "deployments", "manifest"):
        path = folder / (name + (".json" if name == "manifest" else ".jsonl"))
        (tmp_path / path.name).symlink_to(path)
    case = run(tmp_path, scores, broad=False, verify=False)
    case["decision"]["replay"]["errors"] += 1
    (tmp_path / "case.json").write_text(json.dumps(case))
    with pytest.raises(ValueError, match="differs"):
        run(tmp_path, scores, broad=False, verify=True)


def test_replay_is_independent_of_the_suspect_cohort(fixtures):
    folder, _ = fixtures
    data = Dataset(folder)
    alert = next(a for a in data.detect("stateful")[0] if a.case.start.hour == 10)
    rule, original = data.replay(alert)
    assert original.recommended
    # Shift some observations to another fictional network without changing
    # fingerprints. This must change coverage, even with the same alert counts.
    cohort = [e for e in alert.events if rule.matches(e)]
    for event in cohort[:80]:
        event["asn"] = 64519
    changed = next(a for a in data.detect("stateful")[0] if a.case.start.hour == 10)
    _, result = data.replay(changed)
    assert result.suspicious_total == original.suspicious_total == 285
    assert result.suspicious_hits == 205 and "LOW_COVERAGE" in result.reasons
    assert result.case.evidence_version != original.case.evidence_version
