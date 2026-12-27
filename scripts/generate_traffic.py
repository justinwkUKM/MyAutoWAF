#!/usr/bin/env python3
"""Deterministic synthetic HTTP telemetry generator for MyAutoWAF.

Generates strictly allowlisted request telemetry (`events.jsonl`) and a
separate grading key (`labels.jsonl`) for `shop.test` and `docs.test`.
No real IP addresses, credentials, cookies, bodies, or raw query strings
are ever produced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

START_TS = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

# RFC 5398 documentation / private ASN range for synthetic fixtures
ORDINARY_ASNS = [64512, 64513, 64514, 64515, 64516, 64517, 64518, 64519]
CRAWLER_ASN = 64540
SCAN_ASN = 64541
STUFFING_ASN = 64542
MIX_SHIFT_ASN = 64543

ORDINARY_JA4S = [
    ("t13d1516h2_8daaf6152771_b0da82dd1658", "chrome"),
    ("t13d1516h2_8daaf6152771_e5627efa2ab1", "firefox"),
    ("t13d1516h2_a09f3c656075_14788d8d241b", "safari"),
    ("t13d1516h2_5b57614c22b0_3d5424432f57", "edge"),
]
CRAWLER_JA4 = ("t13d1412h2_77c8912a0011_99aabbcc1122", "bot")
SCAN_JA4_A = ("t13d1208h1_441122334455_deadbeef0001", "unknown")
SCAN_JA4_B = ("t13d1208h1_441122334455_deadbeef0002", "unknown")
STUFFING_JA4 = ("t13d1310h2_998877665544_cafebabe0003", "unknown")
MIX_SHIFT_JA4 = ("t13d1309h1_112233445566_feedface0004", "unknown")

SHOP_ROUTES = [
    ("GET", "/", 0.30),
    ("GET", "/products/{id}", 0.45),
    ("GET", "/search", 0.15),
    ("POST", "/login", 0.07),
    ("POST", "/password-reset", 0.03),
]

DOCS_ROUTES = [
    ("GET", "/", 0.25),
    ("GET", "/docs/{slug}", 0.60),
    ("GET", "/search", 0.15),
]


def _pick_weighted(rng: random.Random, choices: list[tuple[str, str, float]]) -> tuple[str, str]:
    roll = rng.random()
    acc = 0.0
    for method, route, weight in choices:
        acc += weight
        if roll <= acc:
            return method, route
    return choices[-1][0], choices[-1][1]


def _diurnal_multiplier(minute_of_day: int) -> float:
    # Smooth daytime peak around 14:00 UTC, trough around 02:00 UTC
    radians = (minute_of_day - 120) / 1440.0 * 2.0 * math.pi
    return 0.75 + 0.50 * (0.5 - 0.5 * math.cos(radians))


def generate_dataset(days: int = 8, seed: int = 42, out_dir: Path | str = "generated") -> dict:
    if days < 2:
        raise ValueError("days must be at least 2 (baseline history + incident day)")

    rng = random.Random(seed)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    events_file = out_path / "events.jsonl"
    labels_file = out_path / "labels.jsonl"
    deployments_file = out_path / "deployments.jsonl"
    canary_events_file = out_path / "canary_events.jsonl"
    manifest_file = out_path / "manifest.json"

    canary_rng = random.Random(f"canary:{seed}")
    next_id = {"shop.test": 1, "docs.test": 1}
    label_counts: Counter[str] = Counter()
    zone_counts: Counter[str] = Counter()
    deployment_records: list[dict] = []
    canary_events: list[dict] = []
    receipts: Counter[tuple[str, datetime]] = Counter()

    def write_event(
        ef,
        lf,
        *,
        zone: str,
        ts: datetime,
        method: str,
        route: str,
        status: int,
        duration_ms: int,
        client_id: str,
        asn: int,
        ja4: str,
        browser_family: str,
        verified_bot: bool | None,
        incident_id: str | None,
        label: str,
    ) -> None:
        eid = next_id[zone]
        next_id[zone] += 1
        event = {
            "zone": zone,
            "event_id": eid,
            "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "method": method,
            "route": route,
            "status": status,
            "duration_ms": duration_ms,
            "client_id": client_id,
            "asn": asn,
            "ja4": ja4,
            "browser_family": browser_family,
            "verified_bot": verified_bot,
        }
        grade = {
            "zone": zone,
            "event_id": eid,
            "incident_id": incident_id,
            "label": label,
        }
        ef.write(json.dumps(event, separators=(",", ":")) + "\n")
        lf.write(json.dumps(grade, separators=(",", ":")) + "\n")
        label_counts[label] += 1
        zone_counts[zone] += 1
        receipts[zone, ts.replace(minute=ts.minute // 10 * 10, second=0)] += 1

    total_windows = days * 144  # 144 ten-minute windows per day
    incident_day = days - 1

    with events_file.open("w", encoding="utf-8") as ef, labels_file.open("w", encoding="utf-8") as lf:
        for w in range(total_windows):
            day_idx = w // 144
            win_in_day = w % 144
            win_start = START_TS + timedelta(minutes=10 * w)
            mult = _diurnal_multiplier(win_in_day * 10)

            # 1. Ordinary baseline traffic for both zones
            for zone, base_count, routes in (
                ("shop.test", 20, SHOP_ROUTES),
                ("docs.test", 40, DOCS_ROUTES),
            ):
                count = max(5, int(round(base_count * mult + rng.randint(-2, 2))))
                for i in range(count):
                    offset_s = min(599, int(i * (600 / max(count, 1))) + rng.randint(0, 2))
                    method, route = _pick_weighted(rng, routes)
                    ja4, browser = rng.choice(ORDINARY_JA4S)
                    status = 404 if rng.random() < 0.01 else 200
                    verified_bot: bool | None = None if rng.random() < 0.15 else False
                    write_event(
                        ef,
                        lf,
                        zone=zone,
                        ts=win_start + timedelta(seconds=offset_s),
                        method=method,
                        route=route,
                        status=status,
                        duration_ms=rng.randint(18, 95),
                        client_id=f"c-{rng.randint(1, 400):04d}",
                        asn=rng.choice(ORDINARY_ASNS),
                        ja4=ja4,
                        browser_family=browser,
                        verified_bot=verified_bot,
                        incident_id=None,
                        label="normal",
                    )

            # 2. Labeled scenarios on the final day (and earlier days if multi-week)
            # For 21+ days, put independent incidents in each seven-day period.
            # Shorter fixtures retain a quiet baseline and a final incident day.
            is_scenario_day = day_idx == incident_day or (days >= 21 and day_idx % 7 == 3)
            if not is_scenario_day:
                continue

            tag = f"d{day_idx + 1}"

            # Trusted deployment & maintenance records (stored separately from labels.jsonl)
            if win_in_day == 29:  # 04:50-05:00 window -> release at 04:58 UTC before 05:00 broken_deploy
                deployment_records.append({
                    "record_id": f"rel-shop-{tag}",
                    "zone": "shop.test",
                    "ts": (win_start + timedelta(minutes=8)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "event_type": "deployment",
                    "route": "/products/{id}",
                    "source": "ci-deploy-log",
                    "summary": "Catalog product template rollout",
                })
            if win_in_day == 47:  # 07:50-08:00 window -> scheduled crawl notice at 07:55 UTC
                deployment_records.append({
                    "record_id": f"maint-docs-{tag}",
                    "zone": "docs.test",
                    "ts": (win_start + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "event_type": "maintenance",
                    "route": "/docs/{slug}",
                    "source": "ops-schedule",
                    "summary": "Scheduled search-index crawl window",
                })

            # 02:00–02:20 UTC: Benign promotion on shop.test (windows 12, 13)
            if win_in_day in (12, 13):
                for i in range(70):
                    ja4, browser = rng.choice(ORDINARY_JA4S)
                    write_event(
                        ef,
                        lf,
                        zone="shop.test",
                        ts=win_start + timedelta(seconds=min(599, i * 8 + rng.randint(0, 3))),
                        method="GET",
                        route="/products/{id}" if i % 3 else "/",
                        status=404 if rng.random() < 0.02 else 200,
                        duration_ms=rng.randint(25, 110),
                        client_id=f"c-{rng.randint(1, 800):04d}",
                        asn=rng.choice(ORDINARY_ASNS),
                        ja4=ja4,
                        browser_family=browser,
                        verified_bot=False,
                        incident_id=f"promo-{tag}",
                        label="promotion",
                    )

            # 05:00–05:10 UTC: Broken deployment on shop.test (window 30)
            if win_in_day == 30:
                for i in range(55):
                    ja4, browser = rng.choice(ORDINARY_JA4S)
                    write_event(
                        ef,
                        lf,
                        zone="shop.test",
                        ts=win_start + timedelta(seconds=min(599, i * 10 + rng.randint(0, 4))),
                        method="GET",
                        route="/products/{id}",
                        status=500 if i % 2 == 0 else 404,
                        duration_ms=rng.randint(120, 450),
                        client_id=f"c-{rng.randint(1, 400):04d}",
                        asn=rng.choice(ORDINARY_ASNS),
                        ja4=ja4,
                        browser_family=browser,
                        verified_bot=False,
                        incident_id=f"deploy-{tag}",
                        label="broken_deploy",
                    )

            # 08:00–08:10 UTC: Verified crawler burst on docs.test (window 48)
            if win_in_day == 48:
                for i in range(110):
                    write_event(
                        ef,
                        lf,
                        zone="docs.test",
                        ts=win_start + timedelta(seconds=min(599, i * 5 + rng.randint(0, 2))),
                        method="GET",
                        route="/docs/{slug}",
                        status=200,
                        duration_ms=rng.randint(15, 45),
                        client_id="bot-crawler-01",
                        asn=CRAWLER_ASN,
                        ja4=CRAWLER_JA4[0],
                        browser_family=CRAWLER_JA4[1],
                        verified_bot=True,
                        incident_id=f"crawler-{tag}",
                        label="verified_crawler",
                    )

            # 10:00–10:40 UTC: 4-window sustained route scan on shop.test (windows 60..63)
            # Mid-campaign JA4 pivot on windows 62..63 to test 30-min split & overlap merge
            if win_in_day in (60, 61, 62, 63):
                ja4, browser = SCAN_JA4_A if win_in_day in (60, 61) else SCAN_JA4_B
                for i in range(95):
                    route = ("/unmatched", "/search", "/products/{id}")[i % 3]
                    status = 404 if route == "/unmatched" else 404 if rng.random() < 0.8 else 200
                    write_event(
                        ef,
                        lf,
                        zone="shop.test",
                        ts=win_start + timedelta(seconds=min(599, i * 6 + rng.randint(0, 2))),
                        method="GET",
                        route=route,
                        status=status,
                        duration_ms=rng.randint(12, 40),
                        client_id=f"scan-{rng.randint(1, 15):02d}",
                        asn=SCAN_ASN,
                        ja4=ja4,
                        browser_family=browser,
                        verified_bot=False,
                        incident_id=f"scan-{tag}",
                        label="route_scan",
                    )

            # 14:00–14:20 UTC: Credential stuffing on shop.test (windows 84, 85)
            if win_in_day in (84, 85):
                for i in range(120):
                    route = "/login" if i % 4 != 0 else "/password-reset"
                    status = 401 if i % 5 != 0 else 429
                    write_event(
                        ef,
                        lf,
                        zone="shop.test",
                        ts=win_start + timedelta(seconds=min(599, i * 4 + rng.randint(0, 2))),
                        method="POST",
                        route=route,
                        status=status,
                        duration_ms=rng.randint(80, 220),
                        client_id=f"stuff-{rng.randint(1, 20):02d}",
                        asn=STUFFING_ASN,
                        ja4=STUFFING_JA4[0],
                        browser_family=STUFFING_JA4[1],
                        verified_bot=False,
                        incident_id=f"stuffing-{tag}",
                        label="credential_stuffing",
                    )

            # 16:00–16:10 UTC: AI-agent canary recon & tarpit trips (window 96)
            # Emitted strictly to canary_events.jsonl to keep events.jsonl schema unchanged.
            if win_in_day == 96:
                agent_profiles = (
                    (
                        "tarpit",
                        [
                            ("html_comment", "canary_token_hit", 0, False, False, "sawtooth_pause"),
                            ("honeytoken", "corrupted_canary_repaired", 0, True, True, "sawtooth_pause"),
                            ("tarpit", "tarpit_step", 1, True, True, "burst_fast"),
                            ("tarpit", "tarpit_step", 2, True, True, "sawtooth_pause"),
                            ("tarpit", "tarpit_step", 3, True, True, "burst_fast"),
                            ("tarpit", "tarpit_step", 4, True, True, "sawtooth_pause"),
                        ],
                    ),
                    (
                        "alert",
                        [
                            ("sentinel_path", "static_sentinel_hit", 0, False, False, "burst_fast"),
                            ("http_header", "decoy_header_replay", 0, False, True, "sawtooth_pause"),
                            ("error_json", "canary_token_hit", 0, False, True, "sawtooth_pause"),
                        ],
                    ),
                    (
                        "shadow",
                        [
                            ("sentinel_path", "static_sentinel_hit", 0, False, False, "steady"),
                            ("honeytoken", "corrupted_canary_repaired", 0, True, False, "sawtooth_pause"),
                        ],
                    ),
                )
                for idx, (mode, steps) in enumerate(agent_profiles):
                    session_hash = hashlib.sha256(
                        f"agent-recon:{seed}:{tag}:{idx}".encode("utf-8")
                    ).hexdigest()[:16]
                    offset_s = canary_rng.randint(5, 40) + idx * 90
                    for surface, signal, depth, repaired, swapped, cadence in steps:
                        canary_events.append({
                            "observed_at": (win_start + timedelta(seconds=min(599, offset_s))).strftime(
                                "%Y-%m-%dT%H:%M:%SZ"
                            ),
                            "mode": mode,
                            "surface": surface,
                            "signal": signal,
                            "session_hash": session_hash,
                            "tarpit_depth": depth,
                            "repaired_canary": repaired,
                            "ua_swapped": swapped,
                            "cadence_bucket": cadence,
                        })
                        offset_s += canary_rng.randint(2, 12)

            # 18:00–18:10 UTC: Traffic mix shift on docs.test (window 108)
            if win_in_day == 108:
                for i in range(130):
                    write_event(
                        ef,
                        lf,
                        zone="docs.test",
                        ts=win_start + timedelta(seconds=min(599, i * 4 + rng.randint(0, 2))),
                        method="GET",
                        route="/search",
                        status=404 if rng.random() < 0.75 else 200,
                        duration_ms=rng.randint(60, 180),
                        client_id=f"mix-{rng.randint(1, 25):02d}",
                        asn=MIX_SHIFT_ASN,
                        ja4=MIX_SHIFT_JA4[0],
                        browser_family=MIX_SHIFT_JA4[1],
                        verified_bot=False,
                        incident_id=f"mix-{tag}",
                        label="mix_shift",
                    )

    # Write the collector's counts independently of the replay reader.
    with (out_path / "windows.jsonl").open("w", encoding="utf-8") as wf:
        for zone in sorted(next_id):
            for w in range(total_windows):
                start = START_TS + timedelta(minutes=10 * w)
                row = {"zone": zone, "start": start.isoformat(), "count": receipts[zone, start]}
                wf.write(json.dumps(row, separators=(",", ":")) + "\n")

    with deployments_file.open("w", encoding="utf-8") as df:
        for rec in deployment_records:
            df.write(json.dumps(rec, separators=(",", ":")) + "\n")

    with canary_events_file.open("w", encoding="utf-8") as cf:
        for rec in canary_events:
            cf.write(json.dumps(rec, separators=(",", ":")) + "\n")

    manifest = {
        "seed": seed,
        "days": days,
        "start_ts": START_TS.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_events": sum(zone_counts.values()),
        "deployment_records": len(deployment_records),
        "canary_events": len(canary_events),
        "zones": dict(sorted(zone_counts.items())),
        "labels": dict(sorted(label_counts.items())),
    }
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic MyAutoWAF traffic and labels.")
    parser.add_argument("--days", type=int, default=8, help="Number of days to generate (default: 8).")
    parser.add_argument("--seed", type=int, default=42, help="PRNG seed for deterministic output (default: 42).")
    parser.add_argument("--out-dir", type=Path, default=Path("generated"), help="Output directory (default: generated).")
    args = parser.parse_args()

    manifest = generate_dataset(days=args.days, seed=args.seed, out_dir=args.out_dir)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
