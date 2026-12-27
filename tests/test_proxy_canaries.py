"""Fast ASGI unit/integration tests for canary wiring in deployment/waf_proxy.py."""

from __future__ import annotations

import asyncio
import gzip
import importlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

httpx = pytest.importorskip("httpx")
pytest.importorskip("fastapi")
psycopg = pytest.importorskip("psycopg")

DEPLOYMENT_DIR = str(Path(__file__).resolve().parents[1] / "deployment")
if DEPLOYMENT_DIR not in sys.path:
    sys.path.insert(0, DEPLOYMENT_DIR)


class _AsyncBytesStream(httpx.AsyncByteStream):
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def __aiter__(self):
        yield self._data


def _stream_response(status_code: int, body: bytes, headers: dict[str, str] | None = None):
    return httpx.Response(status_code, headers=headers or {}, stream=_AsyncBytesStream(body))


def _load_proxy(monkeypatch: pytest.MonkeyPatch, **env: str):
    defaults = {
        "ORIGIN_URL": "http://origin.test:8001",
        "WAF_MODE": "enforce",
        "WAF_LAYERS": "both",
        "WAF_SHADOW_RULE": "",
        "WAF_CANARY_MODE": "off",
        "WAF_CANARY_STEALTH": "",
        "WAF_CANARY_SECRET": "unit-test-secret-key",
    }
    defaults.update(env)
    for k, v in defaults.items():
        monkeypatch.setenv(k, v)
    import waf_proxy

    return importlib.reload(waf_proxy)


def _run(coro):
    return asyncio.run(coro)


def _mock_origin(handler):
    real_client = httpx.AsyncClient

    def factory(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    return factory


def test_canary_off_preserves_existing_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    wp = _load_proxy(monkeypatch, WAF_CANARY_MODE="off")

    def origin(request: httpx.Request) -> httpx.Response:
        return _stream_response(200, b"<html><body>hi</body></html>", {"content-type": "text/html"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wp.app), base_url="http://waf.test") as client:
            with patch.object(httpx, "AsyncClient", _mock_origin(origin)), \
                 patch.object(wp.history, "gate", return_value=(False, False, None)):
                res = await client.get("/")
                assert res.status_code == 200
                assert res.text == "<html><body>hi</body></html>"
                assert "x-debug-hint" not in res.headers
                assert "x-waf-canary" not in res.headers
                assert res.headers["x-waf-decision"] == "pass"

    _run(run())


def test_canary_shadow_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    wp = _load_proxy(monkeypatch, WAF_CANARY_MODE="off", WAF_SHADOW_RULE="canary")
    recorded: list[tuple] = []

    def origin(request: httpx.Request) -> httpx.Response:
        return _stream_response(404, b'{"detail":"not found"}', {"content-type": "application/json"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wp.app), base_url="http://waf.test") as client:
            with patch.object(httpx, "AsyncClient", _mock_origin(origin)), \
                 patch.object(wp.history, "gate", return_value=(False, False, None)), \
                 patch.object(wp.history, "record_canary_hit", side_effect=lambda *a: recorded.append(a)):
                res = await client.get("/internal/v2/export")
                assert res.status_code == 404
                assert res.headers["x-waf-decision"] == "pass"
                assert res.headers["x-waf-shadow"] == "canary"
                assert "x-debug-hint" not in res.headers
                assert res.text == '{"detail":"not found"}'
                assert len(recorded) == 1
                assert recorded[0][0] == "shadow"

    _run(run())


def test_canary_alert_dispenser_and_lure_injection(monkeypatch: pytest.MonkeyPatch) -> None:
    wp = _load_proxy(monkeypatch, WAF_CANARY_MODE="alert")
    hits: list[tuple] = []

    gz_payload = gzip.compress(b"<html><body>hi</body></html>")

    def origin(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/gzip":
            return _stream_response(
                200,
                gz_payload,
                {"content-type": "text/html", "content-encoding": "gzip"},
            )
        if request.url.path == "/missing":
            return _stream_response(
                404,
                b'{"detail":"missing"}',
                {"content-type": "application/json"},
            )
        return _stream_response(200, b"<html><body>shop</body></html>", {"content-type": "text/html"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wp.app), base_url="http://waf.test") as client:
            with patch.object(httpx, "AsyncClient", _mock_origin(origin)), \
                 patch.object(wp.history, "gate", return_value=(False, False, None)), \
                 patch.object(wp.history, "record_canary_hit", side_effect=lambda *a: hits.append(a)), \
                 patch.object(wp.history, "upsert_canary_session", return_value=0):
                # Dispenser returns 200 and NEVER logs a hit
                robots = await client.get("/robots.txt")
                assert robots.status_code == 200
                assert "Disallow: /_canary/" in robots.text
                assert hits == []

                # HTML 200 gets passive comment + decoy headers
                home = await client.get("/")
                assert home.status_code == 200
                assert "<!--" in home.text and "/_canary/" in home.text
                assert "x-debug-hint" in home.headers
                assert "link" in home.headers

                # Compressed body is NOT mutated (remains valid gzip with original content)
                gz = await client.get("/gzip")
                assert gz.status_code == 200
                assert gz.text == "<html><body>hi</body></html>"
                assert "<!--" not in gz.text

                # Sentinel hit in alert mode forwards and tags X-WAF-Canary
                sentinel = await client.get("/internal/v2/export")
                assert sentinel.status_code == 200
                assert "x-waf-canary" in sentinel.headers
                assert len(hits) == 1

    _run(run())


def test_canary_enforce_stop_switch_and_fail_open(monkeypatch: pytest.MonkeyPatch) -> None:
    wp = _load_proxy(monkeypatch, WAF_CANARY_MODE="enforce")

    def origin(request: httpx.Request) -> httpx.Response:
        return _stream_response(200, b"<html><body>ok</body></html>", {"content-type": "text/html"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wp.app), base_url="http://waf.test") as client:
            with patch.object(httpx, "AsyncClient", _mock_origin(origin)):
                # Active enforce -> 403
                with patch.object(wp.history, "gate", return_value=(False, False, None)), \
                     patch.object(wp.history, "record_canary_hit"):
                    res = await client.get("/internal/v2/export")
                    assert res.status_code == 403
                    assert res.json() == {"blocked_by": "canary"}
                    assert res.headers["x-waf-decision"] == "canary"
                    assert "x-waf-canary" in res.headers

                # Stop switch -> bypasses blocking AND response injection
                with patch.object(wp.history, "gate", return_value=(True, False, None)):
                    res = await client.get("/internal/v2/export")
                    assert res.status_code == 200
                    assert res.headers["x-waf-decision"] == "stopped"
                    assert res.text == "<html><body>ok</body></html>"
                    assert "x-debug-hint" not in res.headers

                # DB outage -> fail-open degraded
                with patch.object(wp.history, "gate", side_effect=psycopg.OperationalError("down")):
                    res = await client.get("/internal/v2/export")
                    assert res.status_code == 200
                    assert res.headers["x-waf-decision"] == "degraded"
                    assert "x-debug-hint" not in res.headers

    _run(run())


def test_canary_tarpit_stealth_and_forged_token_no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    wp = _load_proxy(monkeypatch, WAF_CANARY_MODE="tarpit")
    token = wp.canaries.mint_token("testnonce1")
    sessions_called: list[tuple] = []

    def origin(request: httpx.Request) -> httpx.Response:
        return _stream_response(200, b"origin")

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wp.app), base_url="http://waf.test") as client:
            with patch.object(httpx, "AsyncClient", _mock_origin(origin)), \
                 patch.object(wp.history, "gate", return_value=(False, False, None)), \
                 patch.object(wp.history, "record_canary_hit"), \
                 patch.object(wp.history, "upsert_canary_session", side_effect=lambda *a, **kw: (sessions_called.append((a, kw)), 1)[1]), \
                 patch.object(wp.history, "fetch_canary_template", return_value=None):
                # Verified token -> tarpit 200, X-Robots-Tag, stealth masks headers
                res = await client.get(f"/_canary/{token}")
                assert res.status_code == 200
                assert res.headers["x-robots-tag"] == "noindex, nofollow"
                assert res.headers["x-waf-decision"] == "pass"
                assert "x-waf-canary" not in res.headers
                assert len(sessions_called) == 1

                # Forged token -> 404, MUST NOT create a canary_sessions row
                forged = await client.get("/_canary/forged.000000000000000000000000")
                assert forged.status_code == 404
                assert forged.headers["x-waf-decision"] == "pass"
                assert "x-waf-canary" not in forged.headers
                assert len(sessions_called) == 1

    _run(run())


def test_canary_206_partial_content_and_stale_etag_invalidation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wp = _load_proxy(monkeypatch, WAF_CANARY_MODE="alert")

    def origin(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/partial":
            return _stream_response(
                206,
                b"<b>",
                {
                    "content-type": "text/html; charset=utf-8",
                    "content-range": "bytes 0-2/100",
                    "etag": '"partial-etag"',
                    "content-length": "3",
                },
            )
        if request.method == "HEAD":
            return _stream_response(
                200,
                b"",
                {
                    "content-type": "text/html; charset=utf-8",
                    "etag": '"head-etag"',
                    "content-length": "42",
                },
            )
        body = b"<html><body>shop</body></html>"
        return _stream_response(
            200,
            body,
            {
                "content-type": "text/html; charset=utf-8",
                "etag": '"full-html-etag"',
                "content-md5": "1B2M2Y8AsgTpgAmY7PhCfg==",
                "digest": "sha-256=abcdef==",
                "repr-digest": "sha-256=:abcdef=:",
                "content-length": str(len(body)),
            },
        )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wp.app), base_url="http://waf.test"
        ) as client:
            with patch.object(httpx, "AsyncClient", _mock_origin(origin)), \
                 patch.object(wp.history, "gate", return_value=(False, False, None)):
                # 3-byte HTTP 206 with Content-Range + ETag must remain 3 bytes with metadata preserved
                partial = await client.get("/partial")
                assert partial.status_code == 206
                assert partial.content == b"<b>"
                assert len(partial.content) == 3
                assert partial.headers["content-range"] == "bytes 0-2/100"
                assert partial.headers["etag"] == '"partial-etag"'
                assert partial.headers["content-length"] == "3"

                # HEAD response must not mutate body and preserves ETag + Content-Length
                head = await client.head("/")
                assert head.status_code == 200
                assert head.content == b""
                assert head.headers["etag"] == '"head-etag"'
                assert head.headers["content-length"] == "42"

                # 200 text/html with ETag -> body mutated, ETag & Content-Length & digests stripped
                full = await client.get("/")
                assert full.status_code == 200
                assert "<!-- diagnostic-canary:" in full.text
                for stale in ("etag", "content-length", "content-md5", "digest", "repr-digest"):
                    assert stale not in full.headers

    _run(run())
