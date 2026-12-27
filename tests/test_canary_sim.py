"""Tests for synthetic AI-agent canary telemetry generation and schema isolation."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.generate_traffic import generate_dataset
from tests.test_generator import ALLOWED_EVENT_KEYS, FORBIDDEN_KEYS

ALLOWED_CANARY_KEYS = {
    "observed_at",
    "mode",
    "surface",
    "signal",
    "session_hash",
    "tarpit_depth",
    "repaired_canary",
    "ua_swapped",
    "cadence_bucket",
}

CANARY_FORBIDDEN_KEYS = FORBIDDEN_KEYS | {
    "ip",
    "client_ip",
    "remote_addr",
    "user_agent",
    "headers",
    "raw_path",
    "token",
    "secret",
}


def test_canary_events_deterministic_and_separate(tmp_path: Path) -> None:
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"

    m1 = generate_dataset(days=2, seed=42, out_dir=d1)
    m2 = generate_dataset(days=2, seed=42, out_dir=d2)

    assert m1 == m2
    assert m1["canary_events"] > 0
    assert (d1 / "canary_events.jsonl").read_bytes() == (d2 / "canary_events.jsonl").read_bytes()
    assert (d1 / "events.jsonl").read_bytes() == (d2 / "events.jsonl").read_bytes()


def test_canary_events_allowlist_and_zero_pii(tmp_path: Path) -> None:
    manifest = generate_dataset(days=8, seed=42, out_dir=tmp_path)
    canary_file = tmp_path / "canary_events.jsonl"
    assert canary_file.exists()

    rows = [json.loads(line) for line in canary_file.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == manifest["canary_events"] >= 11

    surfaces = set()
    signals = set()
    modes = set()
    max_depth = 0
    repaired_seen = False
    swapped_seen = False

    for row in rows:
        assert set(row.keys()) == ALLOWED_CANARY_KEYS
        assert CANARY_FORBIDDEN_KEYS.isdisjoint(row.keys())
        assert isinstance(row["observed_at"], str) and row["observed_at"].endswith("Z")
        assert isinstance(row["session_hash"], str) and len(row["session_hash"]) == 16
        assert isinstance(row["tarpit_depth"], int) and row["tarpit_depth"] >= 0
        assert isinstance(row["repaired_canary"], bool)
        assert isinstance(row["ua_swapped"], bool)
        assert row["cadence_bucket"] in {"sawtooth_pause", "burst_fast", "steady"}

        surfaces.add(row["surface"])
        signals.add(row["signal"])
        modes.add(row["mode"])
        max_depth = max(max_depth, row["tarpit_depth"])
        repaired_seen = repaired_seen or row["repaired_canary"]
        swapped_seen = swapped_seen or row["ua_swapped"]

    assert {"html_comment", "honeytoken", "tarpit", "sentinel_path", "http_header", "error_json"} <= surfaces
    assert {"canary_token_hit", "corrupted_canary_repaired", "tarpit_step", "static_sentinel_hit"} <= signals
    assert {"tarpit", "alert", "shadow"} <= modes
    assert max_depth >= 4
    assert repaired_seen and swapped_seen


def test_events_jsonl_backward_compatibility(tmp_path: Path) -> None:
    generate_dataset(days=2, seed=42, out_dir=tmp_path)
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events
    for ev in events:
        assert set(ev.keys()) == ALLOWED_EVENT_KEYS
        assert FORBIDDEN_KEYS.isdisjoint(ev.keys())
