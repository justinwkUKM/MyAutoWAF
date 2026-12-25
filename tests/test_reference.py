"""Verification test suite for the MyAutoWAF reference implementations (Stages 1–8)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from myautowaf.baselines import bucket_events, compute_baseline, floor_to_window
from myautowaf.detector import Candidate, evaluate_window, group_candidates
from myautowaf.explanations import build_grounded_explanation, route_dual_review, validate_counts_answer
from myautowaf.importer import ImportReceipt, InMemoryEventStore
from myautowaf.ranking import IncidentSpan, chronological_split, evaluate_ranking
from myautowaf.replay import CandidateRule, replay_rule
from myautowaf.review import IncidentRecord, ReviewService, Reviewer
from myautowaf.simulator import OfflineRuleSimulator
from scripts.generate_traffic import STUFFING_ASN, STUFFING_JA4, generate_dataset


# --- Stage 1: Import receipts & allowlist redaction ---


def test_stage1_import_receipt_and_redaction() -> None:
    store = InMemoryEventStore()
    batch = [
        {"zone": "shop.test", "event_id": 1, "status": 200, "cookie": "secret-session", "authorization": "Bearer xyz"},
        {"zone": "docs.test", "event_id": 1, "status": 200},
        {"zone": "shop.test", "event_id": 1, "status": 200},  # duplicate
        {"event_id": 2, "status": 200},  # invalid: missing zone
    ]

    first = store.import_rows(batch)
    assert first == ImportReceipt(inserted=2, duplicate=1, invalid=1)
    assert first.total == 4

    second = store.import_rows(batch)
    assert second == ImportReceipt(inserted=0, duplicate=3, invalid=1)

    for ev in store.all_events():
        assert "cookie" not in ev
        assert "authorization" not in ev


# --- Stage 2: Half-open windows & median/MAD baselines ---


def test_stage2_half_open_windows_and_mad() -> None:
    t1 = datetime(2026, 1, 1, 10, 9, 59, tzinfo=timezone.utc)
    t2 = datetime(2026, 1, 1, 10, 10, 0, tzinfo=timezone.utc)
    assert floor_to_window(t1) == datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    assert floor_to_window(t2) == datetime(2026, 1, 1, 10, 10, 0, tzinfo=timezone.utc)

    b_ok = compute_baseline([18, 19, 20, 21, 22])
    assert b_ok.sufficient is True
    assert b_ok.median_value == 20.0
    assert b_ok.mad == 1.0

    # Two incomplete slots out of seven -> 5 complete -> qualifies
    assert compute_baseline([20, None, 20, 20, None, 20, 20]).sufficient is True
    # Three incomplete slots out of seven -> 4 complete -> insufficient
    assert compute_baseline([20, None, None, 20, None, 20, 20]).sufficient is False


# --- Stage 3: Boundary detector & 30-minute incident grouper ---


def test_stage3_detector_boundaries_and_guards() -> None:
    assert evaluate_window(20, 60, 30) == "REVIEW"
    assert evaluate_window(20, 59, 30) == "QUIET"
    assert evaluate_window(20, 60, 29) == "QUIET"
    assert evaluate_window(20, 120, 12) == "QUIET"
    assert evaluate_window(20, 0, 0) == "QUIET"
    assert evaluate_window(0, 10, 10) == "NEEDS_BASELINE"
    assert evaluate_window(20, 120, 100, complete=False) == "INCOMPLETE"


def test_stage3_incident_grouping_cap_and_overlap() -> None:
    t0 = datetime(2026, 1, 8, 10, 0, tzinfo=timezone.utc)
    cands = [
        Candidate("shop.test", "scan", t0 + timedelta(minutes=10 * i), "g1")
        for i in range(4)
    ]
    incidents = group_candidates(cands)
    assert [len(i.candidates) for i in incidents] == [3, 1]

    # Changed group with 2 shared normalized pairs + same error class merges;
    # '/unmatched' does not count toward overlap.
    shared = frozenset({("GET", "/products/{id}"), ("GET", "/search"), ("GET", "/unmatched")})
    merge_pair = [
        Candidate("shop.test", "scan", t0, "g1", shared, "4xx"),
        Candidate("shop.test", "scan", t0 + timedelta(minutes=10), "g2", shared, "4xx"),
    ]
    assert len(group_candidates(merge_pair)) == 1

    # Different zone stays separate even with identical overlap
    diff_zone = [
        Candidate("shop.test", "scan", t0, "g1", shared, "4xx"),
        Candidate("docs.test", "scan", t0 + timedelta(minutes=10), "g2", shared, "4xx"),
    ]
    assert len(group_candidates(diff_zone)) == 2


# --- Stage 4: Replay safety gates & exact integer threshold ---


def test_stage4_exact_threshold_and_safety_gates() -> None:
    rule = CandidateRule("narrow", "shop.test", {"asn": 64542, "ja4": "bad"})
    susp = [{"zone": "shop.test", "asn": 64542, "ja4": "bad", "verified_bot": False} for _ in range(10)]
    hist_9999 = [{"zone": "shop.test", "asn": 64512, "ja4": "ok", "verified_bot": False} for _ in range(9998)]
    hist_9999.append({"zone": "shop.test", "asn": 64542, "ja4": "bad", "verified_bot": False})

    # 1 / 9999 > 0.01% even though it rounds to 0.01% at 2 decimal places
    res_over = replay_rule(rule, suspicious_events=susp, benign_now_events=[], historical_events=hist_9999)
    assert res_over.recommended is False
    assert "HISTORICAL_IMPACT_TOO_HIGH" in res_over.reasons

    # 1 / 10000 == 0.01% exactly -> passes
    hist_10000 = hist_9999 + [{"zone": "shop.test", "asn": 64512, "ja4": "ok", "verified_bot": False}]
    res_ok = replay_rule(rule, suspicious_events=susp, benign_now_events=[], historical_events=hist_10000)
    assert res_ok.recommended is True

    # Verified bot match blocks recommendation even at 0.01%
    hist_bot = hist_10000[:-1] + [{"zone": "shop.test", "asn": 64542, "ja4": "bad", "verified_bot": True}]
    res_bot = replay_rule(rule, suspicious_events=susp, benign_now_events=[], historical_events=hist_bot)
    assert res_bot.recommended is False
    assert "MATCHES_VERIFIED_BOT" in res_bot.reasons


# --- Stage 5: Zone isolation, audit trail & idempotent alerts ---


def test_stage5_permissions_audit_and_notifications() -> None:
    svc = ReviewService()
    svc.add_incident(IncidentRecord("shop-01", "shop.test", "100 errors in 120 requests"))

    shop_viewer = Reviewer("viewer", frozenset({"shop.test"}), frozenset())
    shop_reviewer = Reviewer("sam", frozenset({"shop.test"}), frozenset({"shop.test"}))
    docs_only = Reviewer("docs-user", frozenset({"docs.test"}), frozenset({"docs.test"}))

    with pytest.raises(PermissionError):
        svc.get_incident(docs_only, "shop-01")

    assert svc.get_incident(shop_viewer, "shop-01").zone == "shop.test"
    with pytest.raises(PermissionError):
        svc.submit_review(
            shop_viewer,
            submission_id="sub-0",
            incident_id="shop-01",
            ts=datetime(2026, 1, 8, 0, 15, tzinfo=timezone.utc),
            action="dismissed",
            reason="unauthorized",
        )

    t1 = datetime(2026, 1, 8, 0, 15, tzinfo=timezone.utc)
    e1 = svc.submit_review(
        shop_reviewer,
        submission_id="sub-1",
        incident_id="shop-01",
        ts=t1,
        action="dismissed",
        reason="broken link",
    )
    e1_retry = svc.submit_review(
        shop_reviewer,
        submission_id="sub-1",
        incident_id="shop-01",
        ts=t1,
        action="dismissed",
        reason="broken link",
    )
    assert e1 == e1_retry
    assert len(svc.get_incident(shop_reviewer, "shop-01").audit_log) == 1

    assert svc.send_notification(zone="shop.test", incident_id="shop-01", notification_type="initial", destination="ops") is True
    assert svc.send_notification(zone="shop.test", incident_id="shop-01", notification_type="initial", destination="ops") is False
    assert svc.send_notification(zone="shop.test", incident_id="shop-01", notification_type="initial", destination="sec") is True


# --- Stage 6: Ranking budgets & leak-free chronological splits ---


def test_stage6_ranking_and_chronological_split() -> None:
    actual = set("ACEF")
    rules_m = evaluate_ranking("ABCDE", actual, budget=3)
    model_m = evaluate_ranking("EACBD", actual, budget=3)
    assert rules_m.precision == pytest.approx(2 / 3)
    assert rules_m.recall == pytest.approx(0.5)
    assert model_m.precision == pytest.approx(1.0)
    assert model_m.recall == pytest.approx(0.75)

    empty_m = evaluate_ranking("", actual, budget=0)
    assert empty_m.precision is None
    assert empty_m.recall == 0.0

    val_start = datetime(2026, 1, 22, 0, 0, tzinfo=timezone.utc)
    test_start = datetime(2026, 1, 29, 0, 0, tzinfo=timezone.utc)
    split = chronological_split(
        [
            IncidentSpan("i1", datetime(2026, 1, 5, tzinfo=timezone.utc), datetime(2026, 1, 5, 1, tzinfo=timezone.utc)),
            IncidentSpan("i2", datetime(2026, 1, 23, tzinfo=timezone.utc), datetime(2026, 1, 23, 1, tzinfo=timezone.utc)),
            IncidentSpan("cross", datetime(2026, 1, 28, 23, 50, tzinfo=timezone.utc), datetime(2026, 1, 29, 0, 20, tzinfo=timezone.utc)),
            IncidentSpan("i3", datetime(2026, 1, 30, tzinfo=timezone.utc), datetime(2026, 1, 30, 1, tzinfo=timezone.utc)),
        ],
        val_start=val_start,
        test_start=test_start,
    )
    assert split.train == ("i1",)
    assert split.validation == ("i2",)
    assert split.test == ("i3",)
    assert split.quarantined == ("cross",)


# --- Stage 7: Dual-reviewer voting & strict schema validation ---


def test_stage7_voting_and_explanation_guard() -> None:
    verdicts = ("alert", "benign", "abstain")
    escalations = sum(1 for a in verdicts for b in verdicts if route_dual_review(a, b) == "escalate_human")
    assert escalations == 7
    assert route_dual_review("alert", "alert") == "explain"
    assert route_dual_review("benign", "benign") == "record_benign"

    evidence = {"requests": 120, "errors": 100}
    assert validate_counts_answer({"requests": 120, "errors": 100}, evidence) is True
    assert validate_counts_answer({"requests": 120, "errors": 100.0}, evidence) is False
    assert validate_counts_answer({"requests": 120, "errors": 100, "action": "block"}, evidence) is False
    assert validate_counts_answer(None, evidence) is False

    res_ok = build_grounded_explanation(
        {"requests": 120, "errors": 100},
        evidence=evidence,
        valid_evidence_ids={"window-17"},
        cited_evidence_ids={"window-17"},
    )
    assert res_ok.source == "verified"

    res_bad_ref = build_grounded_explanation(
        {"requests": 120, "errors": 100},
        evidence=evidence,
        valid_evidence_ids={"window-17"},
        cited_evidence_ids={"window-99"},
    )
    assert res_bad_ref.source == "fallback"


# --- Stage 8: Persistent offline rule simulator ---


def test_stage8_simulator_expiry_rollback_stop_and_restart() -> None:
    sim = OfflineRuleSimulator(max_active_per_zone=1)
    assert sim.activate(transition_id="t1", rule_id="r1", zone="shop.test", start_minute=0, expiry_minute=20) == "activated"
    assert sim.is_active("r1", 0) is True
    assert sim.is_active("r1", 19) is True
    assert sim.is_active("r1", 20) is False
    assert sim.is_active("r1", 5, history_complete=False) is False

    # Per-zone capacity limit
    assert sim.activate(transition_id="t2", rule_id="r2", zone="shop.test", start_minute=5, expiry_minute=25) == "deferred_capacity"
    assert sim.activate(transition_id="t3", rule_id="r3", zone="docs.test", start_minute=5, expiry_minute=25) == "activated"

    # Global stop persists across restart and clearing does not resurrect retired rules
    sim.trigger_global_stop(transition_id="t4", minute=10)
    restarted = OfflineRuleSimulator.restore(sim.snapshot())
    assert restarted.is_active("r1", 10) is False
    assert restarted.is_active("r3", 10) is False
    assert restarted.activate(transition_id="t5", rule_id="r4", zone="shop.test", start_minute=11, expiry_minute=30) == "blocked_stop"

    restarted.clear_global_stop(transition_id="t6", minute=12)
    assert restarted.is_active("r1", 13) is False
    assert restarted.is_active("r3", 13) is False


# --- End-to-end check with generated synthetic traffic ---


def test_end_to_end_generated_credential_stuffing_replay(tmp_path: Path) -> None:
    generate_dataset(days=8, seed=42, out_dir=tmp_path)
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    labels = [json.loads(line) for line in (tmp_path / "labels.jsonl").read_text().splitlines()]
    label_by_key = {(r["zone"], r["event_id"]): r["label"] for r in labels}

    day8_start = "2026-01-08T00:00:00Z"
    shop_hist = [e for e in events if e["zone"] == "shop.test" and e["ts"] < day8_start]
    stuffing_susp = [
        e for e in events
        if e["zone"] == "shop.test" and label_by_key[(e["zone"], e["event_id"])] == "credential_stuffing"
    ]
    stuffing_benign_now = [
        e for e in events
        if e["zone"] == "shop.test"
        and "2026-01-08T14:00:00Z" <= e["ts"] < "2026-01-08T14:20:00Z"
        and label_by_key[(e["zone"], e["event_id"])] == "normal"
    ]

    narrow_rule = CandidateRule(
        "stuffing-asn-ja4",
        "shop.test",
        {"method": "POST", "asn": STUFFING_ASN, "ja4": STUFFING_JA4[0]},
    )
    res = replay_rule(
        narrow_rule,
        suspicious_events=stuffing_susp,
        benign_now_events=stuffing_benign_now,
        historical_events=shop_hist,
    )
    assert res.recommended is True
    assert res.suspicious_hits == len(stuffing_susp)
    assert res.prior_hits == 0
    assert res.benign_now_hits == 0

    # Verify bucket_events aggregates cleanly on generated data
    buckets = bucket_events(shop_hist)
    assert len(buckets) == 7 * 144
