"""One rolling window for the shop's two stock-check fixtures."""
import sys
from datetime import timedelta

import psycopg

WINDOW = timedelta(seconds=10)
HOLD = timedelta(seconds=20)
BASELINE = 5  # A teaching fixture, not a learned production baseline.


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


if __name__ == "__main__":
    if sys.argv[1:] not in (["stop"], ["reset"]):
        raise SystemExit("Usage: python history.py stop|reset")
    with connect() as db:
        db.execute("""
            UPDATE control SET stopped = %s, since = clock_timestamp(), blocked_until = NULL
        """, (sys.argv[1] == "stop",))
    print("Stopped. Both layers now pass through." if sys.argv[1] == "stop"
          else "Resumed with an empty window and no active rule.")
