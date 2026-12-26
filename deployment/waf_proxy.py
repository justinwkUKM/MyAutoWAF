"""A teaching reverse proxy for small HTTP requests and responses."""
import os

import httpx
import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import history

MODE = os.environ.get("WAF_MODE", "alert")
LAYERS = os.environ.get("WAF_LAYERS", "both")
SHADOW_RULE = os.environ.get("WAF_SHADOW_RULE", "").strip()
ORIGIN = httpx.URL(os.environ["ORIGIN_URL"])
CLOUD_ORIGIN = ORIGIN.scheme == "https"
if MODE not in ("alert", "enforce") or LAYERS not in ("stateless", "both"):
    raise ValueError("Choose alert/enforce and stateless/both")
if SHADOW_RULE not in ("", "missing_stock", "shadow_marker"):
    raise ValueError("Choose empty, missing_stock, or shadow_marker for WAF_SHADOW_RULE")
if (not ORIGIN.host or ORIGIN.raw_path != b"/" or ORIGIN.userinfo or ORIGIN.fragment
        or ORIGIN.scheme not in ("http", "https")):
    raise ValueError("Use a bare HTTP or HTTPS origin without credentials")
if CLOUD_ORIGIN and (not ORIGIN.host.endswith(".run.app") or ORIGIN.port is not None):
    raise ValueError("Lesson 9B requires the canonical HTTPS Cloud Run service URL")
if not CLOUD_ORIGIN and ORIGIN.host.endswith(".run.app"):
    raise ValueError("Cloud Run service URLs require HTTPS")


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
HOP = {b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization",
       b"te", b"trailer", b"transfer-encoding", b"upgrade", b"proxy-connection"}


def clean(headers, incoming=False):
    # Preserve duplicate fields, including Set-Cookie. Never trust client lab metadata.
    skip = HOP.copy()
    for name, value in headers:
        if name.lower() == b"connection":
            skip.update(token.strip().lower() for token in value.split(b","))
    if incoming:
        skip.update({b"host", b"content-length", b"forwarded", b"x-real-ip"})
        if CLOUD_ORIGIN or os.getenv("K_SERVICE"):
            # The Cloud Run caller's identity token belongs at the ingress.
            skip.update({b"authorization", b"x-serverless-authorization",
                         b"x-goog-iap-jwt-assertion", b"x-goog-authenticated-user-email",
                         b"x-goog-authenticated-user-id"})
    return [(name.lower(), value) for name, value in headers
            if name.lower() not in skip and
            not name.lower().startswith((b"x-waf-", b"x-lab-", b"x-forwarded-"))]


async def origin_identity():
    # Ask Cloud Run for a short-lived ID token scoped to the configured shop.
    # Use a separate client so no browser headers or cookies reach the metadata service.
    endpoint = ("http://metadata.google.internal/computeMetadata/v1/"
                "instance/service-accounts/default/identity")
    async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
        result = await client.get(endpoint, headers={"Metadata-Flavor": "Google"},
                                  params={"audience": str(ORIGIN).rstrip("/")})
        result.raise_for_status()
        return b"Bearer " + result.content.strip()


async def forward(request):
    # Copy only the request target onto the administrator-configured origin.
    target = request.scope["raw_path"]
    if request.scope["query_string"]:
        target += b"?" + request.scope["query_string"]
    url = ORIGIN.copy_with(raw_path=target)
    headers = clean(request.headers.raw, True)
    if CLOUD_ORIGIN:
        headers.append((b"x-serverless-authorization", await origin_identity()))
    # Per-request clients prevent cookies from crossing browser sessions.
    async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
        async with client.stream(request.method, url, headers=headers,
                                 content=await request.body()) as upstream:
            body = b"".join([chunk async for chunk in upstream.aiter_raw()])
            response = Response(body, status_code=upstream.status_code)
            response.raw_headers = clean(upstream.headers.raw)
            return response


def evaluate_shadow(request: Request, path: str) -> str | None:
    """Evaluate an optional shadow policy without touching enforcement, timers, or counts."""
    if not SHADOW_RULE:
        return None
    if SHADOW_RULE == "missing_stock" and request.method == "GET" and path == "demo/missing":
        return "would-block:missing_stock"
    if SHADOW_RULE == "shadow_marker" and "shadow" in request.query_params.getlist("waf_test"):
        return "would-block:shadow_marker"
    return "pass"


def report(response, decision, counts=None, shadow=None):
    response.headers["X-WAF-Mode"] = MODE
    response.headers["X-WAF-Layers"] = LAYERS
    response.headers["X-WAF-Decision"] = decision
    if shadow is not None:
        response.headers["X-WAF-Shadow"] = shadow
    if counts:
        response.headers["X-WAF-Total"] = str(counts[0])
        response.headers["X-WAF-Errors"] = str(counts[1])
    response.headers["Cache-Control"] = "no-store"
    return response


@app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def proxy(request: Request, path: str):
    # This harmless marker lets us demonstrate a signature on the first request.
    signature = "flag" in request.query_params.getlist("waf_test")
    shadow = evaluate_shadow(request, path)
    stock = LAYERS == "both" and request.method == "GET" and path in (
        "demo/available", "demo/missing"
    )
    decision, counts = "pass", None
    try:
        stopped, active, generation = await run_in_threadpool(history.gate)
        if stopped:
            decision = "stopped"
        elif signature:
            decision = "stateless"
        elif stock and path == "demo/missing" and active and MODE == "enforce":
            decision = "stateful"
        if MODE == "enforce" and decision in ("stateless", "stateful"):
            return report(JSONResponse({"blocked_by": decision}, 403), decision, shadow=shadow)
    except psycopg.Error:
        # A lost stop-switch connection must never leave a stale block in effect.
        decision = "degraded"

    try:
        response = await forward(request)
    except (httpx.HTTPError, httpx.InvalidURL):
        return report(JSONResponse({"error": "origin unavailable"}, 502), "origin-error", shadow=shadow)

    if stock and decision == "pass":
        try:
            decision, counts = await run_in_threadpool(
                history.observe, MODE, response.status_code, generation
            )
        except psycopg.Error:
            decision = "degraded"
    return report(response, decision, counts, shadow=shadow)
