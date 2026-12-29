"""One rolling window for the shop's two stock-check fixtures."""
import sys
from datetime import timedelta

import psycopg

WINDOW = timedelta(seconds=10)
HOLD = timedelta(seconds=20)
BASELINE = 5  # A teaching fixture, not a learned production baseline.
CANARY_TTL = timedelta(hours=24)
CANARY_MAX_HITS = 10000
CANARY_MAX_SESSIONS = 2000


def review(total, errors):
    return total >= 3 * BASELINE and errors * 2 >= total


def connect():
    # libpq reads PGHOST, PGUSER, PGDATABASE and PGPASSWORD from Compose.
    return psycopg.connect(connect_timeout=2, options="-c statement_timeout=1000")


def gate():
    with connect() as db:
        return db.execute("""
            SELECT stopped, coalesce(clock_timestamp() < blocked_until, false), since
            FROM control
        """).fetchone()


def observe(mode, status, generation):
    """Record completed upstream responses only. Serialize competing updates."""
    with connect() as db:
        stopped, since, until = db.execute(
            "SELECT stopped, since, blocked_until FROM control FOR UPDATE"
        ).fetchone()
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        if stopped or since != generation or (mode == "enforce" and until and now < until):
            return "pass", None
        db.execute("DELETE FROM observations WHERE observed_at <= %s", (now - WINDOW,))
        db.execute("INSERT INTO observations VALUES (%s, %s, %s)", (now, mode, status))
        total, errors = db.execute("""
            SELECT count(*), count(*) FILTER (WHERE status >= 400)
            FROM observations WHERE mode = %s AND observed_at >= %s
        """, (mode, since)).fetchone()
        triggered = review(total, errors)
        if triggered and mode == "enforce":
            # Start a fresh window after expiry. Denials cannot extend the hold.
            db.execute("UPDATE control SET blocked_until = %s, since = %s",
                       (now + HOLD, now))
        return ("review" if triggered else "pass"), (total, errors)


def record_canary_hit(
    mode: str,
    surface: str,
    signal: str,
    session_hash: str | None = None,
    tarpit_depth: int = 0,
) -> None:
    """Record an allowlisted canary trip with TTL and max-row pruning."""
    with connect() as db:
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        db.execute("DELETE FROM canary_hits WHERE observed_at <= %s", (now - CANARY_TTL,))
        db.execute(
            """
            INSERT INTO canary_hits (observed_at, mode, surface, signal, session_hash, tarpit_depth)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (now, mode, surface, signal, session_hash, max(0, int(tarpit_depth))),
        )
        total = db.execute("SELECT count(*) FROM canary_hits").fetchone()[0]
        excess = total - CANARY_MAX_HITS
        if excess > 0:
            db.execute(
                """
                DELETE FROM canary_hits
                WHERE id IN (SELECT id FROM canary_hits ORDER BY id ASC LIMIT %s)
                """,
                (excess,),
            )


def _cadence_bucket(delta_seconds: float) -> str:
    if delta_seconds < 0.5:
        return "burst_fast"
    if 1.0 <= delta_seconds <= 6.0:
        return "sawtooth_pause"
    return "steady"


def upsert_canary_session(
    session_hash: str,
    *,
    tarpit_depth: int = 0,
    increment_depth: bool = False,
    repaired_canary: bool = False,
    ua_hash: str | None = None,
) -> int:
    """Atomically upsert a canary session ONLY for HMAC-verified session hashes. Returns current depth."""
    if not isinstance(session_hash, str) or not session_hash.strip():
        raise ValueError("session_hash must be a non-empty verified hex digest")

    req_depth = max(0, int(tarpit_depth))
    inc = 1 if increment_depth else 0
    init_depth = req_depth if req_depth > 0 else inc
    repaired_flag = bool(repaired_canary)
    ua_val = ua_hash or None

    with connect() as db:
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        db.execute("DELETE FROM canary_sessions WHERE last_seen <= %s", (now - CANARY_TTL,))
        depth = db.execute(
            """
            INSERT INTO canary_sessions
                (session_hash, first_seen, last_seen, hit_count, tarpit_depth,
                 ua_swapped, repaired_canary, cadence_bucket, last_ua_hash)
            VALUES (%s, %s, %s, 1, %s, false, %s, 'steady', %s)
            ON CONFLICT (session_hash) DO UPDATE SET
                last_seen = EXCLUDED.last_seen,
                hit_count = canary_sessions.hit_count + 1,
                tarpit_depth = LEAST(32767, GREATEST(canary_sessions.tarpit_depth + %s, %s)),
                ua_swapped = canary_sessions.ua_swapped OR (
                    EXCLUDED.last_ua_hash IS NOT NULL
                    AND canary_sessions.last_ua_hash IS NOT NULL
                    AND EXCLUDED.last_ua_hash <> canary_sessions.last_ua_hash
                ),
                repaired_canary = canary_sessions.repaired_canary OR EXCLUDED.repaired_canary,
                cadence_bucket = CASE
                    WHEN GREATEST(0.0, EXTRACT(EPOCH FROM (EXCLUDED.last_seen - canary_sessions.last_seen))) < 0.5
                        THEN 'burst_fast'
                    WHEN GREATEST(0.0, EXTRACT(EPOCH FROM (EXCLUDED.last_seen - canary_sessions.last_seen))) BETWEEN 1.0 AND 6.0
                        THEN 'sawtooth_pause'
                    ELSE 'steady'
                END,
                last_ua_hash = COALESCE(EXCLUDED.last_ua_hash, canary_sessions.last_ua_hash)
            RETURNING tarpit_depth
            """,
            (
                session_hash,
                now,
                now,
                init_depth,
                repaired_flag,
                ua_val,
                inc,
                req_depth,
            ),
        ).fetchone()[0]
        total = db.execute("SELECT count(*) FROM canary_sessions").fetchone()[0]
        excess = total - CANARY_MAX_SESSIONS
        if excess > 0:
            db.execute(
                """
                DELETE FROM canary_sessions
                WHERE session_hash IN (
                    SELECT session_hash
                    FROM canary_sessions
                    WHERE session_hash <> %s
                    ORDER BY last_seen ASC
                    LIMIT %s
                )
                """,
                (session_hash, excess),
            )
        return int(depth)


def fetch_canary_template(route_pattern: str) -> dict | None:
    """Return the latest non-expired pre-validated decoy template matching route_pattern."""
    with connect() as db:
        row = db.execute(
            """
            SELECT id, surface, route_pattern, status, headers, body
            FROM canary_templates
            WHERE expires_at > clock_timestamp()
              AND (route_pattern = %s OR %s LIKE replace(route_pattern, '*', '%%'))
            ORDER BY (route_pattern = %s) DESC, validated_at DESC
            LIMIT 1
            """,
            (route_pattern, route_pattern, route_pattern),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "surface": row[1],
        "route_pattern": row[2],
        "status": row[3],
        "headers": row[4],
        "body": row[5],
    }


if __name__ == "__main__":
    if sys.argv[1:] not in (["stop"], ["reset"]):
        raise SystemExit("Usage: python history.py stop|reset")
    with connect() as db:
        db.execute("""
            UPDATE control SET stopped = %s, since = clock_timestamp(), blocked_until = NULL
        """, (sys.argv[1] == "stop",))
    print("Stopped. Both layers now pass through." if sys.argv[1] == "stop"
          else "Resumed with an empty window and no active rule.")


def save_intel_snapshot(body: str, etag: str | None, fetched_at) -> None:
    load_intel_snapshot()
    """Persist the last fully validated threat-feed snapshot."""
    with connect() as db:
        db.execute("""
            INSERT INTO intel_snapshot (id, body, etag, fetched_at)
            VALUES (true, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET body = EXCLUDED.body,
                etag = EXCLUDED.etag, fetched_at = EXCLUDED.fetched_at
        """, (body, etag, fetched_at))


def load_intel_snapshot():
    with connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS intel_snapshot (id boolean PRIMARY KEY CHECK (id), body text NOT NULL, etag text, fetched_at timestamptz NOT NULL)")
        return db.execute("SELECT body, etag, fetched_at FROM intel_snapshot WHERE id = true").fetchone()
