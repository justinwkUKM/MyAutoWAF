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
