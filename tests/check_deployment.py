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
    if shadow is not None:
        assert response.getheader("X-WAF-Shadow") == shadow, (path, response.headers)
    if total is not None:
        assert response.getheader("X-WAF-Total") == str(total)
    if status == 403:
        assert decision.encode() in body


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
        compose("exec", "-T", "waf", "python", "history.py", "reset")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check(marker, 403, "stateless")
        # Exact 50% boundary. Ordinary volume alone must not fire.
        for i in range(1, 9):
            check("/demo/available", 200, "pass", i)
        for i in range(9, 16):
            check(missing, 404, "pass", i)
        check(missing, 404, "review", 16)
        check(missing, 403, "stateful")
        check("/unrelated", 404, "pass")
        check(product, 200, "pass")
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
        compose("exec", "-T", "waf", "python", "history.py", "reset")
        port = int(compose("port", "waf", "8080").rsplit(":", 1)[1])
        check(product, 200, "pass", shadow="pass")
        check(missing, 404, "pass", total=1, shadow="would-block:missing_stock")
        compose("stop", "db")
        check(product, 200, "degraded", shadow="pass")
        check(missing, 404, "degraded", shadow="would-block:missing_stock")
        print("Deployment checks passed.")
    finally:
        compose("down", "--volumes", "--rmi", "local")
