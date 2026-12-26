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


def launch(mode, layers, shadow=""):
    ENV.update(WAF_MODE=mode, WAF_LAYERS=layers, WAF_SHADOW_RULE=shadow)
    compose("up", "-d", "--wait", "--build")
    print(f"Checking {mode} / {layers} / shadow={shadow or 'off'}", flush=True)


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
        compose("stop", "db")
        check(product, 200, "degraded", shadow="pass")
        check(missing, 404, "degraded", shadow="would-block:missing_stock")
        print("Deployment checks passed.")
    finally:
        compose("down", "--volumes", "--rmi", "local")
