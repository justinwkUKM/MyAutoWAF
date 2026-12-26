"""Tests for the MyAutoWAF synthetic traffic generator."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.generate_traffic import generate_dataset

ALLOWED_EVENT_KEYS = {
    "zone",
    "event_id",
    "ts",
    "method",
    "route",
    "status",
    "duration_ms",
    "client_id",
    "asn",
    "ja4",
    "browser_family",
    "verified_bot",
}

FORBIDDEN_KEYS = {"cookie", "cookies", "authorization", "body", "query", "raw_url", "password", "label", "incident_id"}


def test_deterministic_generation(tmp_path: Path) -> None:
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"

    m1 = generate_dataset(days=2, seed=7, out_dir=d1)
    m2 = generate_dataset(days=2, seed=7, out_dir=d2)

    assert m1 == m2
    assert (d1 / "windows.jsonl").read_bytes() == (d2 / "windows.jsonl").read_bytes()
    assert (d1 / "events.jsonl").read_bytes() == (d2 / "events.jsonl").read_bytes()
    assert (d1 / "labels.jsonl").read_bytes() == (d2 / "labels.jsonl").read_bytes()


def test_allowlist_and_label_separation(tmp_path: Path) -> None:
    manifest = generate_dataset(days=2, seed=42, out_dir=tmp_path)

    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    labels = [json.loads(line) for line in (tmp_path / "labels.jsonl").read_text().splitlines()]

    assert len(events) == len(labels) == manifest["total_events"]

    seen_keys: set[tuple[str, int]] = set()
    for ev, lb in zip(events, labels):
        assert set(ev.keys()) == ALLOWED_EVENT_KEYS
        assert FORBIDDEN_KEYS.isdisjoint(ev.keys())
        assert (ev["zone"], ev["event_id"]) == (lb["zone"], lb["event_id"])
        assert (ev["zone"], ev["event_id"]) not in seen_keys
        seen_keys.add((ev["zone"], ev["event_id"]))
        assert "?" not in ev["route"]


def test_expected_scenarios_present(tmp_path: Path) -> None:
    manifest = generate_dataset(days=2, seed=42, out_dir=tmp_path)
    expected_labels = {
        "normal",
        "promotion",
        "broken_deploy",
        "verified_crawler",
        "route_scan",
        "credential_stuffing",
        "mix_shift",
    }
    assert expected_labels.issubset(manifest["labels"].keys())
    assert set(manifest["zones"].keys()) == {"docs.test", "shop.test"}


def test_broken_deploy_full_window_counts(tmp_path: Path) -> None:
    """Lesson 11 regression check: full 05:00-05:10 UTC shop.test window with seed 42."""
    from collections import Counter

    generate_dataset(days=8, seed=42, out_dir=tmp_path)
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    window = [
        e
        for e in events
        if e["zone"] == "shop.test"
        and "2026-01-08T05:00:00Z" <= e["ts"] < "2026-01-08T05:10:00Z"
    ]
    counts = Counter(e["status"] for e in window)
    errors = sum(1 for e in window if e["status"] >= 400)

    assert len(window) == 69
    assert errors == 55
    assert counts[500] == 28
    assert counts[404] == 27
    assert counts[200] == 14
    receipts = [json.loads(line) for line in (tmp_path / "windows.jsonl").read_text().splitlines()]
    assert len(receipts) == 8 * 144 * 2
    assert {"zone": "shop.test", "start": "2026-01-08T05:00:00+00:00", "count": 69} in receipts
    assert sum(e["route"] == "/products/{id}" and e["status"] == 200 for e in window) == 8


def test_deployments_jsonl_separate_from_labels(tmp_path: Path) -> None:
    manifest = generate_dataset(days=8, seed=42, out_dir=tmp_path)
    dep_file = tmp_path / "deployments.jsonl"
    assert dep_file.exists()
    records = [json.loads(line) for line in dep_file.read_text().splitlines()]
    assert len(records) == manifest["deployment_records"] >= 2

    shop_releases = [r for r in records if r["zone"] == "shop.test" and r["event_type"] == "deployment"]
    assert any(r["ts"] == "2026-01-08T04:58:00Z" and r["route"] == "/products/{id}" for r in shop_releases)
    for rec in records:
        assert FORBIDDEN_KEYS.isdisjoint(rec.keys())


def test_chronological_splits_have_both_classes(tmp_path: Path) -> None:
    generate_dataset(days=21, seed=42, out_dir=tmp_path)
    classes = [set(), set(), set()]
    incidents = [set(), set(), set()]
    attacks = {"route_scan", "credential_stuffing", "mix_shift"}
    with (tmp_path / "events.jsonl").open() as events, (tmp_path / "labels.jsonl").open() as labels:
        for event_line, label_line in zip(events, labels, strict=True):
            event, label = json.loads(event_line), json.loads(label_line)
            day = int(event["ts"][8:10])
            split = (day - 1) // 7
            classes[split].add("attack" if label["label"] in attacks else "benign")
            if label["label"] in attacks:
                incidents[split].add(label["incident_id"])
    assert all(group == {"attack", "benign"} for group in classes)
    assert all(incidents[i].isdisjoint(incidents[j]) for i in range(3) for j in range(i + 1, 3))


def test_scan_pivot_has_two_shared_anomalous_routes(tmp_path: Path) -> None:
    generate_dataset(days=2, seed=42, out_dir=tmp_path)
    windows = {}
    with (tmp_path / "events.jsonl").open() as events, (tmp_path / "labels.jsonl").open() as labels:
        for event_line, label_line in zip(events, labels, strict=True):
            event, label = json.loads(event_line), json.loads(label_line)
            if label["label"] != "route_scan":
                continue
            minute = int(event["ts"][14:16]) // 10 * 10
            window = windows.setdefault(minute, {"fingerprints": set(), "pairs": set(), "statuses": []})
            window["fingerprints"].add(event["ja4"])
            if event["route"] != "/unmatched":
                window["pairs"].add((event["method"], event["route"]))
            window["statuses"].append(event["status"])
    before, after = windows[10], windows[20]
    assert len(windows) == 4
    assert before["fingerprints"].isdisjoint(after["fingerprints"])
    assert len(before["pairs"] & after["pairs"]) >= 2
    assert all(sum(400 <= status < 500 for status in w["statuses"]) > len(w["statuses"]) / 2 for w in (before, after))
