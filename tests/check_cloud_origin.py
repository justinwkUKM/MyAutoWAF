"""Run inside the built WAF image. No live Google APIs or credentials needed."""
import asyncio
import os
from unittest.mock import patch

import httpx

os.environ.update(ORIGIN_URL="https://demo-shop.run.app/", WAF_MODE="enforce")
import waf_proxy


async def check():
    real_client = httpx.AsyncClient
    calls = []
    token_status = 200

    def service(request):
        calls.append(request.url.host)
        if request.url.host == "metadata.google.internal":
            assert request.headers["metadata-flavor"] == "Google"
            assert request.url.params["audience"] == "https://demo-shop.run.app"
            assert "cookie" not in request.headers and "authorization" not in request.headers
            return httpx.Response(token_status, content=b"test-identity")
        assert request.url.host == "demo-shop.run.app"
        assert request.url.scheme == "https"
        assert request.url.raw_path == b"/products/42?a=1&a=2"
        assert request.headers.get_list("x-serverless-authorization") == ["Bearer test-identity"]
        assert "authorization" not in request.headers and "x-goog-iap-jwt-assertion" not in request.headers
        return httpx.Response(302, headers={"location": "https://elsewhere.invalid/"},
                              stream=httpx.ByteStream(b""))

    def mocked_client(**kwargs):
        return real_client(transport=httpx.MockTransport(service), **kwargs)

    transport = httpx.ASGITransport(app=waf_proxy.app)
    async with real_client(transport=transport, base_url="https://front.example") as browser:
        with patch.object(httpx, "AsyncClient", mocked_client), \
             patch.object(waf_proxy.history, "gate", return_value=(False, False, None)):
            response = await browser.get("/products/42?waf_test=flag")
            assert response.status_code == 403 and calls == []
            response = await browser.get("/products/42?a=1&a=2", headers={
                "Authorization": "Bearer browser", "X-Serverless-Authorization": "untrusted",
                "X-Goog-IAP-JWT-Assertion": "untrusted", "Cookie": "session=dummy",
            })
            assert response.status_code == 302
            assert calls == ["metadata.google.internal", "demo-shop.run.app"]
            token_status = 503
            response = await browser.get("/products/42")
            assert response.status_code == 502
            assert calls[2:] == ["metadata.google.internal"]


asyncio.run(check())
print("Mock Cloud Run identity and origin checks passed.")
