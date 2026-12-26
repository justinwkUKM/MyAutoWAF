"""Verification test suite for the MyAutoWAF reference implementations (Stages 1–8 + Phases 1–2)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from myautowaf.baselines import bucket_events, compute_baseline, floor_to_window
from myautowaf.detector import Candidate, evaluate_window, group_candidates
from myautowaf.explanations import (
    EvidenceRecord,
    build_grounded_explanation,
    route_dual_review,
    validate_counts_answer,
)
from myautowaf.importer import ImportReceipt, InMemoryEventStore
from myautowaf.policy import evaluate_policy
from myautowaf.ranking import IncidentSpan, chronological_split, evaluate_ranking
from myautowaf.replay import CandidateRule, Case, build_history_coverage, replay_rule
from myautowaf.review import IncidentRecord, Reviewer, ReviewService
from myautowaf.simulator import OfflineRuleSimulator
from scripts.generate_traffic import STUFFING_ASN, STUFFING_JA4, generate_dataset

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
DAY8 = START + timedelta(days=7)
STEP = timedelta(minutes=10)
CASE = Case("shop.test", "shop-01", "v1", DAY8, DAY8 + STEP)


def fixture(n=1008, *, zone="shop.test", name="narrow"):
    hist = [
        dict(event_id=i, zone=zone, ts=START + (i % 1008) * STEP, route="/other", status=200)
        for i in range(n)
    ]
    current = [dict(event_id=n, zone=zone, route="/sample", ts=DAY8, status=404)]
    return CandidateRule(name, zone, {"route": "/sample"}), dict(
        case=replace(CASE, zone=zone),
        suspicious_events=current,
        benign_now_events=[],
        historical_events=hist,
        coverage=receipts(hist, zone),
    )


def receipts(hist, zone="shop.test"):
    counts = {START + i * STEP: 0 for i in range(1008)}
    for e in hist:
        counts[e["ts"]] += 1
    return build_history_coverage(zone=zone, start_ts=START, end_ts=DAY8, window_counts=counts)


def approve(replay):
    case = replay.case
    svc = ReviewService()
    svc.add_incident(IncidentRecord(case.incident_id, case.zone, "test case"))
    zones = frozenset({case.zone})
    return svc.submit_review(
        Reviewer("sam", zones, zones),
        incident_id=case.incident_id,
        submission_id="s1",
        ts=case.end,
        action="simulation_approved",
        reason="passed replay",
        replay=replay,
    )


def decision(name, zone):
    rule, kw = fixture(zone=zone, name=name)
    replay = replay_rule(rule, **kw)
    return evaluate_policy(case=replay.case, replay=replay, approval=approve(replay))


# --- Stage 1: Import receipts & allowlist redaction ---


def test_stage1_import_receipt_and_redaction() -> None:
    store = InMemoryEventStore()
    batch = [
        {
            "zone": "shop.test",
            "event_id": 1,
            "status": 200,
            "cookie": "secret-session",
            "authorization": "Bearer xyz",
        },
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
    cands = [Candidate("shop.test", "scan", t0 + timedelta(minutes=10 * i), "g1") for i in range(4)]
    incidents = group_candidates(cands)
    assert [len(i.candidates) for i in incidents] == [3, 1]

    shared = frozenset({("GET", "/products/{id}"), ("GET", "/search"), ("GET", "/unmatched")})
    merge_pair = [
        Candidate("shop.test", "scan", t0, "g1", shared, "4xx"),
        Candidate("shop.test", "scan", t0 + timedelta(minutes=10), "g2", shared, "4xx"),
    ]
    assert len(group_candidates(merge_pair)) == 1

    diff_zone = [
        Candidate("shop.test", "scan", t0, "g1", shared, "4xx"),
        Candidate("docs.test", "scan", t0 + timedelta(minutes=10), "g2", shared, "4xx"),
    ]
    assert len(group_candidates(diff_zone)) == 2


# --- Stage 4 & Phase 1: Enforceable 7-day coverage, exact 0.01% boundary & verified bots ---


@pytest.mark.parametrize(
    "n,bot,reason",
    [
        (9999, False, "HISTORICAL_IMPACT_TOO_HIGH"),
        (10000, False, None),
        (10000, True, "MATCHES_VERIFIED_BOT"),
    ],
)
def test_stage4_exact_threshold_and_safety_gates(n, bot, reason):
    rule, kw = fixture(n)
    kw["historical_events"][0].update(route="/sample", verified_bot=bot)
    result = replay_rule(rule, **kw)
    assert result.recommended == (reason is None)
    if reason:
        assert reason in result.reasons


def test_phase1_replay_coverage_enforcement():
    rule, kw = fixture()
    hist = kw["historical_events"]
    hist.pop(1)
    cov = receipts(hist)
    assert cov.is_complete and cov.known_empty_windows == 1
    assert replay_rule(rule, **dict(kw, coverage=cov)).recommended
    assert "HISTORY_MISMATCH" in replay_rule(rule, **kw).reasons
    assert "UNKNOWN_COVERAGE" in replay_rule(rule, **dict(kw, coverage=None)).reasons
    for start in (START, START + timedelta(hours=12)):
        short = build_history_coverage(
            zone=CASE.zone,
            start_ts=start,
            end_ts=start + timedelta(days=6),
            window_counts={start + i * STEP: 1 for i in range(864)},
        )
        assert not short.is_complete
        assert "INCOMPLETE_HISTORY" in replay_rule(rule, **dict(kw, coverage=short)).reasons
    for bad in (
        replace(cov, counts=(None,) + cov.counts[1:]),
        replace(cov, counts=(0,) * 144 + cov.counts[144:]),
        replace(cov, start_ts=START - timedelta(days=1), end_ts=DAY8 - timedelta(days=1)),
        replace(cov, zone="docs.test"),
    ):
        assert not replay_rule(rule, **dict(kw, coverage=bad)).recommended


@pytest.mark.parametrize("change", [{"zone": "docs.test"}, {"ts": DAY8}, {"event_id": 1}, {"ts": None}])
def test_unrelated_or_invalid_history(change):
    rule, kw = fixture()
    kw["historical_events"][0].update(change)
    assert not replay_rule(rule, **kw).recommended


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

    assert (
        svc.send_notification(
            zone="shop.test", incident_id="shop-01", notification_type="initial", destination="ops"
        )
        is True
    )
    assert (
        svc.send_notification(
            zone="shop.test", incident_id="shop-01", notification_type="initial", destination="ops"
        )
        is False
    )
    assert (
        svc.send_notification(
            zone="shop.test", incident_id="shop-01", notification_type="initial", destination="sec"
        )
        is True
    )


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
            IncidentSpan(
                "i1",
                datetime(2026, 1, 5, tzinfo=timezone.utc),
                datetime(2026, 1, 5, 1, tzinfo=timezone.utc),
            ),
            IncidentSpan(
                "i2",
                datetime(2026, 1, 23, tzinfo=timezone.utc),
                datetime(2026, 1, 23, 1, tzinfo=timezone.utc),
            ),
            IncidentSpan(
                "cross",
                datetime(2026, 1, 28, 23, 50, tzinfo=timezone.utc),
                datetime(2026, 1, 29, 0, 20, tzinfo=timezone.utc),
            ),
            IncidentSpan(
                "i3",
                datetime(2026, 1, 30, tzinfo=timezone.utc),
                datetime(2026, 1, 30, 1, tzinfo=timezone.utc),
            ),
        ],
        val_start=val_start,
        test_start=test_start,
    )
    assert split.train == ("i1",)
    assert split.validation == ("i2",)
    assert split.test == ("i3",)
    assert split.quarantined == ("cross",)


# --- Stage 7 & Phase 1: Dual-reviewer voting & enforceable citation verification ---


def test_stage7_voting_and_citation_enforcement() -> None:
    verdicts = ("alert", "benign", "abstain")
    escalations = sum(
        1 for a in verdicts for b in verdicts if route_dual_review(a, b) == "escalate_human"
    )
    assert escalations == 7
    assert route_dual_review("alert", "alert") == "explain"
    assert route_dual_review("benign", "benign") == "record_benign"

    evidence = {"requests": 120, "errors": 100}
    assert validate_counts_answer({"requests": 120, "errors": 100}, evidence) is True
    assert validate_counts_answer({"requests": 120, "errors": 100.0}, evidence) is False
    assert validate_counts_answer({"requests": 120, "errors": 100, "action": "block"}, evidence) is False
    assert validate_counts_answer(None, evidence) is False

    records = {
        "ev-shop-v1": EvidenceRecord(
            "ev-shop-v1", "shop.test", "shop-01", "v1", {"requests": 120, "errors": 100}
        ),
        "ev-shop-v2": EvidenceRecord(
            "ev-shop-v2", "shop.test", "shop-01", "v2", {"requests": 120, "errors": 100}
        ),
        "ev-docs-v1": EvidenceRecord(
            "ev-docs-v1", "docs.test", "docs-01", "v1", {"requests": 120, "errors": 0}
        ),
    }
    good_answer = {"requests": 120, "errors": 100}

    # Missing, empty, unrelated (wrong zone/version), and unknown citations all fall back
    for bad_cites in (None, set(), {"ev-docs-v1"}, {"ev-shop-v2"}, {"ev-nonexistent"}):
        res = build_grounded_explanation(
            good_answer,
            evidence=evidence,
            zone="shop.test",
            incident_id="shop-01",
            evidence_version="v1",
            evidence_records=records,
            cited_evidence_ids=bad_cites,
        )
        assert res.source == "fallback"
        assert res.text == "100 errors in 120 requests"

    # Only valid scoped citation supporting the claimed counts earns verified
    res_ok = build_grounded_explanation(
        good_answer,
        evidence=evidence,
        zone="shop.test",
        incident_id="shop-01",
        evidence_version="v1",
        evidence_records=records,
        cited_evidence_ids={"ev-shop-v1"},
    )
    assert res_ok.source == "verified"
    assert res_ok.failed_checks == ()


# --- Stage 8: Persistent offline rule simulator ---


def test_stage8_simulator_expiry_rollback_stop_and_restart() -> None:
    sim = OfflineRuleSimulator(max_active_per_zone=1)
    assert (
        sim.activate(
            transition_id="t1", decision=decision("r1", "shop.test"), start_minute=0, expiry_minute=20
        )
        == "activated"
    )
    assert sim.is_active("r1", 0) is True
    assert sim.is_active("r1", 19) is True
    assert sim.is_active("r1", 20) is False
    assert sim.is_active("r1", 5, history_complete=False) is False

    assert (
        sim.activate(
            transition_id="t2", decision=decision("r2", "shop.test"), start_minute=5, expiry_minute=25
        )
        == "deferred_capacity"
    )
    assert (
        sim.activate(
            transition_id="t3", decision=decision("r3", "docs.test"), start_minute=5, expiry_minute=25
        )
        == "activated"
    )

    sim.trigger_global_stop(transition_id="t4", minute=10)
    restarted = OfflineRuleSimulator.restore(sim.snapshot())
    assert restarted.is_active("r1", 10) is False
    assert restarted.is_active("r3", 10) is False
    assert (
        restarted.activate(
            transition_id="t5", decision=decision("r4", "shop.test"), start_minute=11, expiry_minute=30
        )
        == "blocked_stop"
    )

    restarted.clear_global_stop(transition_id="t6", minute=12)
    assert restarted.is_active("r1", 13) is False
    assert restarted.is_active("r3", 13) is False


# --- Phase 2: Deterministic policy engine across replay, review & simulation ---


def test_phase2_deterministic_policy_traceability():
    rule, kw = fixture()
    passed = replay_rule(rule, **kw)
    approval = approve(passed)
    good = evaluate_policy(case=CASE, replay=passed, approval=approval)
    assert good.simulation_allowed and good.failed_checks == ()
    assert not evaluate_policy(
        case=CASE, replay=passed, approval=approval, global_stop=True
    ).simulation_allowed
    failed = replay_rule(rule, **dict(kw, coverage=None))
    with pytest.raises(ValueError):
        approve(failed)
    withheld = evaluate_policy(case=CASE, replay=failed, ai_verdicts=("alert", "alert"))
    assert withheld.rule_recommendation == "withheld" and withheld.investigation_status == "open"
    sim = OfflineRuleSimulator()
    assert (
        sim.activate(transition_id="a", decision=withheld, start_minute=0, expiry_minute=20)
        == "blocked_policy"
    )
    assert not sim.rules
    for changed in (
        replace(CASE, zone="docs.test"),
        replace(CASE, incident_id="other"),
        replace(CASE, evidence_version="v2"),
    ):
        d = evaluate_policy(case=changed, replay=passed, approval=approval)
        assert "STALE_REPLAY" in d.failed_checks and not d.simulation_allowed
    for changed in (
        replace(passed, rule_name="other"),
        replace(passed, rule_version="r2"),
        replace(passed, conditions=()),
        replace(passed, case=replace(CASE, evidence_version="v2")),
        replace(passed, requests=100),
    ):
        d = evaluate_policy(case=changed.case, replay=changed, approval=approval)
        assert "STALE_APPROVAL" in d.failed_checks and not d.simulation_allowed


# --- End-to-end check with generated synthetic traffic ---


def test_end_to_end_generated_credential_stuffing_replay(tmp_path: Path) -> None:
    generate_dataset(days=8, seed=42, out_dir=tmp_path)
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    labels = [json.loads(line) for line in (tmp_path / "labels.jsonl").read_text().splitlines()]
    label_by_key = {(r["zone"], r["event_id"]): r["label"] for r in labels}

    day8_start = "2026-01-08T00:00:00Z"
    shop_hist = [e for e in events if e["zone"] == "shop.test" and e["ts"] < day8_start]
    stuffing_susp = [
        e
        for e in events
        if e["zone"] == "shop.test" and label_by_key[(e["zone"], e["event_id"])] == "credential_stuffing"
    ]
    stuffing_benign_now = [
        e
        for e in events
        if e["zone"] == "shop.test"
        and "2026-01-08T14:00:00Z" <= e["ts"] < "2026-01-08T14:20:00Z"
        and label_by_key[(e["zone"], e["event_id"])] == "normal"
    ]

    buckets = bucket_events(shop_hist)
    assert len(buckets) == 7 * 144

    start_ts = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    end_ts = datetime(2026, 1, 8, 0, 0, tzinfo=timezone.utc)
    window_counts = {ts: counts[0] for (_, ts), counts in buckets.items()}
    cov = build_history_coverage(
        zone="shop.test", start_ts=start_ts, end_ts=end_ts, window_counts=window_counts
    )

    narrow_rule = CandidateRule(
        "stuffing-asn-ja4",
        "shop.test",
        {"method": "POST", "asn": STUFFING_ASN, "ja4": STUFFING_JA4[0]},
    )
    res = replay_rule(
        narrow_rule,
        case=replace(CASE, start=DAY8 + timedelta(hours=14), end=DAY8 + timedelta(hours=14, minutes=20)),
        suspicious_events=stuffing_susp,
        benign_now_events=stuffing_benign_now,
        historical_events=shop_hist,
        coverage=cov,
    )
    assert res.recommended is True
    assert res.suspicious_hits == len(stuffing_susp)
    assert res.prior_hits == 0
    assert res.benign_now_hits == 0


# --- Phases 3–5: Cross-incident links, tiered investigation, benchmark & capstone ---


def test_phase3_lesson10_incident_links_restart_zone_and_expiry() -> None:
    from myautowaf.links import IncidentLinkStore, IncidentSummary

    t0 = datetime(2026, 1, 8, 10, 40, tzinfo=timezone.utc)
    inc1 = IncidentSummary("inc-1", "shop.test", "fp-a", frozenset({"/search", "/products/{id}"}), "4xx")
    inc2 = IncidentSummary("inc-2", "shop.test", "fp-b", frozenset({"/search", "/products/{id}"}), "4xx")

    store = IncidentLinkStore()
    lk = store.link_if_corroborated(inc1, inc2, now=t0, ttl_hours=6)
    assert (
        lk is not None and len(store.active_links(zone="shop.test", at_ts=t0 + timedelta(hours=1))) == 1
    )

    assert not store.active_links(zone="shop.test", at_ts=t0 - timedelta(seconds=1))
    assert store.link_if_corroborated(inc2, inc1, now=t0 + timedelta(minutes=1)) == lk
    assert len(store.active_links(zone="shop.test", at_ts=t0)) == 1
    assert not store.active_links(zone="shop.test", at_ts=t0 + timedelta(hours=6))
    # Restart preserves valid link before expiry, expires cleanly after ttl_hours
    restarted = IncidentLinkStore.restore(store.snapshot())
    assert len(restarted.active_links(zone="shop.test", at_ts=t0 + timedelta(hours=2))) == 1
    assert len(restarted.active_links(zone="shop.test", at_ts=t0 + timedelta(hours=7))) == 0

    # Different zone and shared-fingerprint-only produce no link
    other_zone = IncidentSummary(
        "inc-3", "docs.test", "fp-a", frozenset({"/search", "/products/{id}"}), "4xx"
    )
    fp_only = IncidentSummary("inc-4", "shop.test", "fp-a", frozenset({"/unmatched"}), "4xx")
    assert restarted.link_if_corroborated(inc1, other_zone, now=t0) is None
    assert restarted.link_if_corroborated(inc1, fp_only, now=t0) is None


def test_phase4_lesson11_tiered_investigation_with_deployment_context(tmp_path: Path) -> None:
    from myautowaf.investigation import DeploymentRecord, investigate_window

    generate_dataset(days=8, seed=42, out_dir=tmp_path)
    events = [json.loads(l) for l in (tmp_path / "events.jsonl").read_text().splitlines()]
    deps = [
        DeploymentRecord(**json.loads(l))
        for l in (tmp_path / "deployments.jsonl").read_text().splitlines()
    ]

    win = [
        e
        for e in events
        if e["zone"] == "shop.test" and "2026-01-08T05:00:00Z" <= e["ts"] < "2026-01-08T05:10:00Z"
    ]
    errors = sum(1 for e in win if e["status"] >= 400)
    assert (len(win), errors) == (69, 55)

    broad = CandidateRule("products-route", "shop.test", {"route": "/products/{id}"})
    hist = [e for e in events if e["zone"] == "shop.test" and e["ts"] < "2026-01-08T00:00:00Z"]
    replay_res = replay_rule(
        broad,
        case=replace(CASE, start=DAY8 + timedelta(hours=5), end=DAY8 + timedelta(hours=5, minutes=10)),
        suspicious_events=[e for e in win if e["status"] >= 400],
        benign_now_events=[e for e in win if e["status"] < 400],
        historical_events=hist,
        coverage=build_history_coverage(
            zone="shop.test",
            start_ts=START,
            end_ts=DAY8,
            window_counts={t: c[0] for (_, t), c in bucket_events(hist).items()},
        ),
    )
    assert replay_res.reasons == ("MATCHES_BENIGN_NOW", "HISTORICAL_IMPACT_TOO_HIGH")
    assert (replay_res.benign_now_hits, replay_res.prior_hits, replay_res.prior_total) == (
        8,
        8906,
        20128,
    )
    quiet = investigate_window(
        detector_decision=evaluate_window(20, 20, 1),
        decision_ts="2026-01-08T05:10:00Z",
        replay=replace(replay_res, requests=20, errors=1),
        deployments=[replace(deps[0], ts="2026-01-08T05:11:00Z")],
    )
    assert not quiet.anomaly_visible and not quiet.plausible_causes

    rep_without = investigate_window(
        detector_decision=evaluate_window(16, len(win), errors),
        decision_ts="2026-01-08T05:10:00Z",
        replay=replay_res,
        deployments=(),
    )
    rep_with = investigate_window(
        detector_decision=evaluate_window(16, len(win), errors),
        decision_ts="2026-01-08T05:10:00Z",
        replay=replay_res,
        deployments=deps,
    )
    assert rep_without.anomaly_visible is True and rep_with.anomaly_visible is True
    assert rep_without.rule_recommended is False and rep_with.rule_recommended is False
    assert rep_without.plausible_causes == ()
    assert any("rel-shop-d8" in c for c in rep_with.plausible_causes)


def test_phase5_lesson12_benchmark_percentiles_and_simplicity_rule() -> None:
    from myautowaf.benchmark import BenchmarkRow, percentile_ms, select_best_config

    samples = [1.8, 2.0, 2.1, 2.2, 2.4, 2.5, 2.7, 3.0, 3.4, 4.1]
    assert percentile_ms(samples, 50) == 2.4
    assert percentile_ms(samples, 95) == 4.1
    assert percentile_ms(samples, 99) == 4.1

    rows = [
        BenchmarkRow("stateless", 1, 0.0, 0.0, 0.0, 0, 1.4, 2.4, 2.4, None, 0, 0, 0),
        BenchmarkRow("stateful", 2, 0.5, 0.5, 1.0, 0, 2.4, 4.1, 4.1, 120.0, 0, 0, 0),
        BenchmarkRow("stateful+ranking", 3, 0.75, 1.0, 0.0, 0, 2.4, 4.1, 4.1, 180.0, 0, 0, 0),
        BenchmarkRow("ranking+ai_review", 4, 0.75, 1.0, 0.0, 0, 2.4, 4.1, 4.1, 2400.0, 6, 1, 0),
    ]
    winner = select_best_config(rows)
    # Simpler stateful+ranking beats ranking+ai_review when recall & FP tie
    assert winner.name == "stateful+ranking"
