"""Exercise a new, isolated Compose project. Run with python3 tests/check_deployment.py."""
import http.client
import os
from pathlib import Path
import secrets
import subprocess
import time

FOLDER = Path(__file__).resolve().parents[1] / "deployment"
PROJECT = "myautowaf-check-" + secrets.token_hex(5)
ENV = dict(os.environ, LAB_DB_PASSWORD=secrets.token_hex(24), WAF_PORT="0",
           ORIGIN_URL="http://origin:8001", WAF_MODE="alert", WAF_LAYERS="both")


def compose(*args):
    return subprocess.check_output(
        ["docker", "compose", "-p", PROJECT, *args], cwd=FOLDER, env=ENV, text=True
    ).strip()


def launch(mode, layers, shadow="", canary_mode="off", canary_secret="", canary_stealth=""):
    ENV.update(
        WAF_MODE=mode,
        WAF_LAYERS=layers,
        WAF_SHADOW_RULE=shadow,
        WAF_CANARY_MODE=canary_mode,
        WAF_CANARY_SECRET=canary_secret,
        WAF_CANARY_STEALTH=canary_stealth,
    )
    compose("up", "-d", "--wait", "--build")
    print(
        f"Checking {mode} / {layers} / shadow={shadow or 'off'} / canary={canary_mode}",
        flush=True,
    )


def check(path, status, decision, total=None, shadow=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read()
    conn.close()
    assert response.status == status, (path, response.status, body[:200])
    assert response.getheader("X-WAF-Decision") == decision, (path, response.headers)
    assert response.getheader("X-WAF-Shadow") == shadow, (path, response.headers)
    if total is not None:
        assert response.getheader("X-WAF-Total") == str(total)
    if status == 403:
        assert decision.encode() in body
    return (response.status, body, decision, response.getheader("X-WAF-Total"),
            response.getheader("X-WAF-Errors"))


def sql(query):
    return compose("exec", "-T", "db", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                   "-U", "lab", "-d", "demo", "-c", query)


def stock_sequence(shadow):
    """Exercise the same 50% boundary with both shadow settings."""
    compose("exec", "-T", "waf", "python", "history.py", "reset")
    passed = "pass" if shadow else None
    flagged = "would-block:missing_stock" if shadow else None
    trace = [check(marker, 403, "stateless", shadow=passed)]
    for i in range(1, 9):
        trace.append(check("/demo/available", 200, "pass", i, passed))
    for i in range(9, 17):
        trace.append(check(missing, 404, "review" if i == 16 else "pass", i, flagged))
    hold = sql("SELECT blocked_until, blocked_until - since = interval '20 seconds' FROM control")
    assert hold.endswith("|t"), hold
    for _ in range(2):
        trace.append(check(missing, 403, "stateful", shadow=flagged))
    trace.append(check("/unrelated", 404, "pass", shadow=passed))
    trace.append(check(product, 200, "pass", shadow=passed))
    assert sql("SELECT blocked_until, blocked_until - since = interval '20 seconds' FROM control") == hold
    assert sql("SELECT count(*) FROM observations, control WHERE mode='enforce' AND observed_at=since") == "1"
    return trace


product = "/products/42"
marker = product + "?waf_test=flag"
missing = "/demo/missing"

if __name__ == "__main__":
    try:
        launch("alert", "both")
        subprocess.run(
            ["docker", "compose", "-p", PROJECT, "exec", "-T", "waf", "python", "-"],
            input=Path(__file__).with_name("check_cloud_origin.py").read_bytes(),
            cwd=FOLDER, env=ENV, check=True,
        )
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check(product, 200, "pass")
        check(marker, 200, "stateless")
        for i in range(1, 17):
            check(missing, 404, "review" if i >= 15 else "pass", i)

        launch("enforce", "stateless")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check(marker, 403, "stateless")
        for _ in range(16):
            check(missing, 404, "pass")

        launch("enforce", "both")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        baseline = stock_sequence(False)
        compose("restart", "waf")
        compose("up", "-d", "--wait")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check(missing, 403, "stateful")
        time.sleep(21)
        check(missing, 404, "pass", 1)
        for i in range(2, 16):
            check(missing, 404, "review" if i == 15 else "pass", i)
        check(missing, 403, "stateful")
        compose("exec", "-T", "waf", "python", "history.py", "stop")
        compose("restart", "waf")
        compose("up", "-d", "--wait")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check(missing, 404, "stopped")
        check(marker, 200, "stopped")
        compose("exec", "-T", "waf", "python", "history.py", "reset")
        check(marker, 403, "stateless")
        check(missing, 404, "pass", 1)

        # Shadow-mode isolation: shadow rule reports X-WAF-Shadow without changing
        # origin responses, enforcement decisions, window counts, or timers.
        launch("enforce", "both", shadow="missing_stock")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        assert stock_sequence(True) == baseline
        compose("exec", "-T", "waf", "python", "history.py", "stop")
        check(missing, 404, "stopped", shadow="would-block:missing_stock")
        lesson_sql = (FOLDER / "incident_links.sql").read_text()
        sql(lesson_sql)
        sql(lesson_sql)
        compose("restart", "db")
        compose("up", "-d", "--wait")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        assert sql("SELECT count(*) FROM incident_links") == "1"
        assert sql("SELECT count(*) FROM incident_links WHERE created_at <= '2026-01-08 11:40+00' AND expires_at > '2026-01-08 11:40+00'") == "1"
        check(missing, 404, "stopped", shadow="would-block:missing_stock")
        compose("exec", "-T", "waf", "python", "history.py", "reset")
        check(missing, 404, "pass", total=1, shadow="would-block:missing_stock")

        # Canary phases 1-3: shadow, alert, enforce, tarpit + stealth, stop-switch, worker --once
        canary_secret = secrets.token_hex(16)
        launch("enforce", "both", shadow="canary", canary_mode="off", canary_secret=canary_secret)
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check("/internal/v2/export", 404, "pass", shadow="canary")
        assert int(sql("SELECT count(*) FROM canary_hits WHERE mode = 'shadow'")) >= 1

        launch("enforce", "both", canary_mode="alert", canary_secret=canary_secret)
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        hits_before = int(sql("SELECT count(*) FROM canary_hits"))
        status, body, _, _, _ = check("/robots.txt", 200, "pass")
        assert b"Disallow: /_canary/" in body
        assert int(sql("SELECT count(*) FROM canary_hits")) == hits_before
        _, home_body, _, _, _ = check("/", 200, "pass")
        assert b"/_canary/" in home_body

        launch("enforce", "both", canary_mode="enforce", canary_secret=canary_secret)
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check("/internal/v2/export", 403, "canary")
        compose("exec", "-T", "waf", "python", "history.py", "stop")
        check("/internal/v2/export", 404, "stopped")
        compose("exec", "-T", "waf", "python", "history.py", "reset")

        launch("enforce", "both", canary_mode="tarpit", canary_secret=canary_secret)
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        minted = compose(
            "exec", "-T", "waf", "python", "-c",
            "import canaries; print(canaries.mint_token('checkdeploy'))"
        )
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        conn.request("GET", f"/_canary/{minted}")
        resp = conn.getresponse()
        resp.read()
        conn.close()
        assert resp.status == 200, resp.status
        assert resp.getheader("X-Robots-Tag") == "noindex, nofollow"
        assert resp.getheader("X-WAF-Decision") == "pass"
        assert resp.getheader("X-WAF-Canary") is None
        assert int(sql("SELECT count(*) FROM canary_sessions")) == 1
        # Forged token must not create a session row
        check("/_canary/forged.000000000000000000000000", 404, "pass")
        assert int(sql("SELECT count(*) FROM canary_sessions")) == 1
        # Offline Phase 3 worker --once smoke check (generates templates + triages session)
        compose("exec", "-T", "waf", "python", "canary_worker.py", "--once")
        assert int(sql("SELECT count(*) FROM canary_templates")) >= 1
        assert int(sql("SELECT count(*) FROM canary_triage")) >= 1

        # Verify documented least-privilege PostgreSQL GRANTs from deployment/google-cloud.md
        # (waf_runtime + canary_worker) including initial insert, repeat upsert, concurrent upsert,
        # record_canary_hit, and fetch_canary_template without permission denied.
        gcp_doc = (FOLDER / "google-cloud.md").read_text(encoding="utf-8")
        grants_sql = None
        for block in gcp_doc.split("```sql\n")[1:]:
            candidate = block.split("\n```", 1)[0]
            if "CREATE ROLE waf_runtime" in candidate:
                grants_sql = candidate
                break
        assert grants_sql is not None, "Could not locate waf_runtime GRANT block in google-cloud.md"
        runtime_pw = secrets.token_hex(16)
        worker_pw = secrets.token_hex(16)
        sql(
            grants_sql
            + f"\nCREATE ROLE waf_runtime_test LOGIN PASSWORD '{runtime_pw}' IN ROLE waf_runtime;"
            + f"\nCREATE ROLE canary_worker_test LOGIN PASSWORD '{worker_pw}' IN ROLE canary_worker;"
        )
        grant_check_script = """
import concurrent.futures
import os
import psycopg
import history

sess = "0123456789abcdef0123456789abcdef"
# 1. Basic gate + canary hit + initial & repeat upsert_canary_session under waf_runtime
history.gate()
history.record_canary_hit("tarpit", "canary_token_path", "canary_path", sess, 0)
d1 = history.upsert_canary_session(
    sess, tarpit_depth=0, increment_depth=True, repaired_canary=False, ua_hash="ua_one"
)
assert d1 == 1, d1
d2 = history.upsert_canary_session(
    sess, tarpit_depth=0, increment_depth=True, repaired_canary=True, ua_hash="ua_two"
)
assert d2 == 2, d2
tpl = history.fetch_canary_template("/internal/v2/export")
assert tpl is not None, "expected template readable by waf_runtime"

# 2. Concurrent atomic upserts for a brand-new session_hash must never raise UniqueViolation
conc_sess = "fedcba9876543210fedcba9876543210"
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
    futs = [
        pool.submit(
            history.upsert_canary_session,
            conc_sess,
            tarpit_depth=0,
            increment_depth=True,
            repaired_canary=(i == 0),
            ua_hash=f"ua_{i % 2}",
        )
        for i in range(6)
    ]
    depths = [f.result() for f in futs]
assert max(depths) == 6, depths

# 3. Least-privilege negative checks: waf_runtime cannot flip control.stopped or write templates
with history.connect() as db:
    try:
        db.execute("UPDATE control SET stopped = true")
        raise AssertionError("waf_runtime must not be able to update control.stopped")
    except psycopg.errors.InsufficientPrivilege:
        db.rollback()
    try:
        db.execute("DELETE FROM canary_templates")
        raise AssertionError("waf_runtime must not be able to modify canary_templates")
    except psycopg.errors.InsufficientPrivilege:
        db.rollback()
print("waf_runtime least-privilege GRANT check passed.")
"""
        subprocess.run(
            [
                "docker", "compose", "-p", PROJECT, "exec", "-T",
                "-e", "PGUSER=waf_runtime_test",
                "-e", f"PGPASSWORD={runtime_pw}",
                "waf", "python", "-",
            ],
            input=grant_check_script.encode("utf-8"),
            cwd=FOLDER,
            env=ENV,
            check=True,
        )
        assert sql(
            "SELECT hit_count, tarpit_depth, ua_swapped, repaired_canary "
            "FROM canary_sessions WHERE session_hash = '0123456789abcdef0123456789abcdef'"
        ) == "2|2|t|t"
        assert sql(
            "SELECT hit_count, tarpit_depth, ua_swapped, repaired_canary "
            "FROM canary_sessions WHERE session_hash = 'fedcba9876543210fedcba9876543210'"
        ) == "6|6|t|t"
        # Verify canary_worker least-privilege role can run offline generation + triage
        subprocess.run(
            [
                "docker", "compose", "-p", PROJECT, "exec", "-T",
                "-e", "PGUSER=canary_worker_test",
                "-e", f"PGPASSWORD={worker_pw}",
                "waf", "python", "canary_worker.py", "--once",
            ],
            cwd=FOLDER,
            env=ENV,
            check=True,
        )

        compose("stop", "db")
        check(product, 200, "degraded")
        check(missing, 404, "degraded")
        print("Deployment checks passed.")
    finally:
        compose("down", "--volumes", "--rmi", "local")
