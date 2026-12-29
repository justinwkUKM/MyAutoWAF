import asyncio
import importlib
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from starlette.requests import Request

DEPLOYMENT = str(Path(__file__).resolve().parents[1] / "deployment")
if DEPLOYMENT not in sys.path:
    sys.path.insert(0, DEPLOYMENT)


def load_proxy(monkeypatch, **values):
    defaults = {
        "ORIGIN_URL": "http://origin.test:8001",
        "WAF_MODE": "alert",
        "WAF_LAYERS": "both",
        "WAF_CANARY_MODE": "off",
        "WAF_INTEL_ENABLED": "true",
        "WAF_INTEL_MODE": "shadow",
        "WAF_INTEL_URL": "https://feed.test/high.txt",
        "IOC_API_KEY": "test-key",
        "WAF_INTEL_MAX_CHANGE_PERCENT": "30",
    }
    for key, value in (defaults | values).items():
        monkeypatch.setenv(key, value)
    import waf_proxy
    return importlib.reload(waf_proxy)


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize(
    "mode,expected_status,expected_decision",
    [("shadow", 200, "pass"), ("enforce", 403, "ip-intelligence")],
)
def test_listed_peer_shadow_and_enforce(monkeypatch, mode, expected_status, expected_decision):
    wp = load_proxy(monkeypatch, WAF_INTEL_MODE=mode)
    wp.INTEL_SNAPSHOT.blocked = frozenset({wp.ipaddress.ip_address("8.8.8.8")})
    wp.INTEL_SNAPSHOT.fetched_at = datetime.now(timezone.utc)

    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wp.app, client=("8.8.8.8", 1234)),
            base_url="http://waf.test",
        ) as client:
            async def forwarded(request):
                return wp.Response(b"ok", status_code=200)

            with patch.object(wp.history, "gate", return_value=(False, False, None)), \
                 patch.object(wp, "forward", forwarded):
                response = await client.get("/")
                assert response.status_code == expected_status
                assert response.headers["x-waf-decision"] == expected_decision
                if mode == "shadow":
                    assert response.headers["x-waf-shadow"] == "would-block:ip-intelligence"
    run(request())


def test_stale_snapshot_is_inactive(monkeypatch):
    wp = load_proxy(monkeypatch)
    wp.INTEL_SNAPSHOT.blocked = frozenset({wp.ipaddress.ip_address("8.8.8.8")})
    wp.INTEL_SNAPSHOT.fetched_at = datetime.now(timezone.utc) - timedelta(days=2)
    assert not wp.intel_match("8.8.8.8")


def test_existing_stop_switch_overrides_ip_enforcement(monkeypatch):
    wp = load_proxy(monkeypatch, WAF_INTEL_MODE="enforce")
    wp.INTEL_SNAPSHOT.blocked = frozenset({wp.ipaddress.ip_address("8.8.8.8")})
    wp.INTEL_SNAPSHOT.fetched_at = datetime.now(timezone.utc)

    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wp.app, client=("8.8.8.8", 1234)),
            base_url="http://waf.test",
        ) as client:
            async def forwarded(req):
                return wp.Response(b"ok", status_code=200)

            with patch.object(wp.history, "gate", return_value=(True, False, None)), \
                 patch.object(wp, "forward", forwarded):
                response = await client.get("/")
                assert response.status_code == 200
                assert response.headers["x-waf-decision"] == "stopped"
    run(request())


def test_forwarded_client_ip_requires_trusted_peer(monkeypatch):
    wp = load_proxy(monkeypatch)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"x-forwarded-for", b"8.8.8.8, 10.0.0.2")],
        "client": ("203.0.113.4", 80),
    }
    request = Request(scope)
    assert wp.trusted_client_ip(request) == "203.0.113.4"

    wp.TRUSTED_PROXY_CIDRS = (wp.ipaddress.ip_network("10.0.0.0/8"),)
    scope["client"] = ("10.0.0.2", 80)
    assert wp.trusted_client_ip(Request(scope)) == "8.8.8.8"


def test_forwarded_chain_skips_trusted_proxy_hops(monkeypatch):
    wp = load_proxy(monkeypatch)
    wp.TRUSTED_PROXY_CIDRS = (wp.ipaddress.ip_network("10.0.0.0/8"),)
    request = Request({
        "type": "http", "method": "GET", "path": "/",
        "headers": [(b"x-forwarded-for", b"8.8.8.8, 10.0.0.3")],
        "client": ("10.0.0.2", 80),
    })
    assert wp.trusted_client_ip(request) == "8.8.8.8"


def test_forwarded_ip_combines_repeated_header_fields(monkeypatch):
    wp = load_proxy(monkeypatch)
    wp.TRUSTED_PROXY_CIDRS = (wp.ipaddress.ip_network("10.0.0.0/8"),)
    request = Request({
        "type": "http", "method": "GET", "path": "/",
        "headers": [
            (b"x-forwarded-for", b"8.8.8.8"),
            (b"x-forwarded-for", b"10.0.0.3"),
        ],
        "client": ("10.0.0.2", 80),
    })
    assert wp.trusted_client_ip(request) == "8.8.8.8"


def test_refresh_is_atomic_and_rejects_large_change(monkeypatch):
    wp = load_proxy(monkeypatch)
    previous = frozenset(wp.ipaddress.ip_address(ip) for ip in
                         ("8.8.8.8", "1.1.1.1", "9.9.9.9", "4.2.2.2"))
    wp.INTEL_SNAPSHOT.blocked = previous

    class Response:
        status_code = 200
        is_redirect = False
        is_error = False
        text = "8.8.4.4\n"
        content = text.encode()
        headers = {"etag": '"new"'}
        def raise_for_status(self): pass
        async def aiter_bytes(self): yield self.text.encode()

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        def stream(self, method, url, headers):
            assert headers["X-API-Key"] == "test-key"
            class Stream:
                async def __aenter__(self): return Response()
                async def __aexit__(self, *args): pass
                async def aiter_bytes(self): yield Response.text.encode()
            return Stream()

    monkeypatch.setattr(wp.history, "save_intel_snapshot", lambda *args: None)
    monkeypatch.setattr(wp.httpx, "AsyncClient", Client)
    run(wp.refresh_intel_once())
    assert wp.INTEL_SNAPSHOT.blocked == previous
    assert wp.INTEL_SNAPSHOT.last_error == "ValueError"


def test_refresh_rejects_same_size_feed_replacement(monkeypatch):
    wp = load_proxy(monkeypatch)
    previous = frozenset(wp.ipaddress.ip_address(ip) for ip in ("8.8.8.8", "1.1.1.1"))
    wp.INTEL_SNAPSHOT.blocked = previous

    class Response:
        status_code = 200
        is_redirect = False
        is_error = False
        text = "8.8.4.4\n9.9.9.9"
        content = text.encode()
        headers = {"etag": '"new"'}
        def raise_for_status(self): pass
        async def aiter_bytes(self): yield self.text.encode()

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        def stream(self, method, url, headers):
            class Stream:
                async def __aenter__(self): return Response()
                async def __aexit__(self, *args): pass
                async def aiter_bytes(self): yield Response.text.encode()
            return Stream()

    monkeypatch.setattr(wp.history, "save_intel_snapshot", lambda *args: None)
    monkeypatch.setattr(wp.httpx, "AsyncClient", Client)
    run(wp.refresh_intel_once())
    assert wp.INTEL_SNAPSHOT.blocked == previous
    assert wp.INTEL_SNAPSHOT.last_error == "ValueError"


def test_refresh_accepts_valid_feed(monkeypatch):
    wp = load_proxy(monkeypatch)

    class Response:
        status_code = 200
        is_redirect = False
        is_error = False
        text = "8.8.8.8\n"
        content = text.encode()
        headers = {"etag": '"v1"'}
        def raise_for_status(self): pass
        async def aiter_bytes(self): yield self.text.encode()

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        def stream(self, method, url, headers):
            class Stream:
                async def __aenter__(self): return Response()
                async def __aexit__(self, *args): pass
                async def aiter_bytes(self): yield Response.text.encode()
            return Stream()

    monkeypatch.setattr(wp.history, "save_intel_snapshot", lambda *args: None)
    monkeypatch.setattr(wp.httpx, "AsyncClient", Client)
    run(wp.refresh_intel_once())
    assert wp.intel_match("8.8.8.8")
    assert wp.INTEL_SNAPSHOT.etag == '"v1"'
