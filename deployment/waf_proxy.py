"""A teaching reverse proxy for small HTTP requests and responses."""
import asyncio
import hashlib
import os

import httpx
import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import canaries
import history
import tarpit


def _parse_stealth(raw: str, canary_mode: str) -> bool:
    val = raw.strip().lower()
    if val in ("1", "true", "yes"):
        return True
    if val in ("0", "false", "no"):
        return False
    if val == "":
        return canary_mode == "tarpit"
    raise ValueError("Choose empty, true, or false for WAF_CANARY_STEALTH")


MODE = os.environ.get("WAF_MODE", "alert")
LAYERS = os.environ.get("WAF_LAYERS", "both")
SHADOW_RULE = os.environ.get("WAF_SHADOW_RULE", "").strip()
CANARY_MODE = os.environ.get("WAF_CANARY_MODE", "off").strip().lower()
CANARY_STEALTH = _parse_stealth(os.environ.get("WAF_CANARY_STEALTH", ""), CANARY_MODE)
ORIGIN = httpx.URL(os.environ["ORIGIN_URL"])
CLOUD_ORIGIN = ORIGIN.scheme == "https"
if MODE not in ("alert", "enforce") or LAYERS not in ("stateless", "both"):
    raise ValueError("Choose alert/enforce and stateless/both")
if SHADOW_RULE not in ("", "missing_stock", "shadow_marker", "canary"):
    raise ValueError("Choose empty, missing_stock, shadow_marker, or canary for WAF_SHADOW_RULE")
if CANARY_MODE not in ("off", "shadow", "alert", "enforce", "tarpit"):
    raise ValueError("Choose off, shadow, alert, enforce, or tarpit for WAF_CANARY_MODE")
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


def evaluate_shadow(request: Request, path: str, canary_hit=None) -> str | None:
    """Evaluate an optional shadow policy without touching enforcement, timers, or counts."""
    if SHADOW_RULE == "missing_stock":
        return "would-block:missing_stock" if (request.method == "GET" and path == "demo/missing") else "pass"
    if SHADOW_RULE == "shadow_marker":
        return "would-block:shadow_marker" if ("shadow" in request.query_params.getlist("waf_test")) else "pass"
    if SHADOW_RULE == "canary" or CANARY_MODE == "shadow":
        return "canary" if canary_hit is not None else "pass"
    return None


def report(response, decision, counts=None, shadow=None, canary_signal=None, stealth=False):
    response.headers["X-WAF-Mode"] = MODE
    response.headers["X-WAF-Layers"] = LAYERS
    response.headers["X-WAF-Decision"] = "pass" if stealth else decision
    if shadow is not None:
        response.headers["X-WAF-Shadow"] = shadow
    if canary_signal and not stealth:
        response.headers["X-WAF-Canary"] = canary_signal
    if counts:
        response.headers["X-WAF-Total"] = str(counts[0])
        response.headers["X-WAF-Errors"] = str(counts[1])
    response.headers["Cache-Control"] = "no-store"
    return response


def _apply_response_lure(response: Response, method: str = "GET") -> Response:
    """Inject passive canary lures while preserving duplicate Set-Cookie and framing safety."""
    orig_raw_headers = list(response.raw_headers)
    hdr_map = {k.decode("latin-1"): v.decode("latin-1") for k, v in orig_raw_headers}
    new_body, new_headers, mutated = canaries.inject_response_lure(
        response.body, response.status_code, hdr_map, canaries.mint_token(), method=method
    )
    if mutated:
        response = Response(new_body, status_code=response.status_code)
        drop = {
            *(name.encode("latin-1") for name in canaries.STALE_METADATA_HEADERS),
            b"x-debug-hint",
            b"link",
        }
    else:
        drop = {b"x-debug-hint", b"link"}
    kept = [(k, v) for k, v in orig_raw_headers if k.lower() not in drop]
    for k, v in new_headers.items():
        if k.lower() in ("x-debug-hint", "link"):
            kept.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    response.raw_headers = kept
    return response


@app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def proxy(request: Request, path: str):
    norm_path = f"/{path}"
    canary_shadow = SHADOW_RULE == "canary" or CANARY_MODE == "shadow"
    canary_active = CANARY_MODE in ("alert", "enforce", "tarpit")

    # Inspect canary headers/tokens BEFORE clean() strips lab/debug headers.
    canary_hit = None
    if canary_active or canary_shadow:
        canary_hit = canaries.inspect_request(norm_path, request.headers, request.query_params)

    # This harmless marker lets us demonstrate a signature on the first request.
    signature = "flag" in request.query_params.getlist("waf_test")
    shadow = evaluate_shadow(request, path, canary_hit)
    stock = LAYERS == "both" and request.method == "GET" and path in (
        "demo/available", "demo/missing"
    )
    decision, counts, canary_signal = "pass", None, None
    stopped = False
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

    if canary_shadow and canary_hit is not None and not stopped and decision != "degraded":
        try:
            await run_in_threadpool(
                history.record_canary_hit,
                "shadow",
                canary_hit.surface,
                canary_hit.signal,
                canary_hit.session_hash if canary_hit.verified else None,
                canary_hit.tarpit_depth,
            )
        except psycopg.Error:
            pass

    if canary_active and not stopped and decision != "degraded":
        if canaries.is_dispenser_path(norm_path):
            rendered = canaries.render_dispenser(norm_path, canaries.mint_token())
            if rendered is not None:
                d_status, d_headers, d_body = rendered
                return report(
                    Response(d_body, status_code=d_status, headers=d_headers),
                    "pass",
                    shadow=shadow,
                    stealth=CANARY_STEALTH,
                )

        if canary_hit is not None and decision == "pass":
            ua_raw = request.headers.get("user-agent", "")
            ua_hash = hashlib.sha256(ua_raw.encode("utf-8")).hexdigest()[:16] if ua_raw else None
            session_depth = canary_hit.tarpit_depth
            try:
                await run_in_threadpool(
                    history.record_canary_hit,
                    CANARY_MODE,
                    canary_hit.surface,
                    canary_hit.signal,
                    canary_hit.session_hash if canary_hit.verified else None,
                    canary_hit.tarpit_depth,
                )
                if canary_hit.verified and canary_hit.session_hash:
                    session_depth = await run_in_threadpool(
                        history.upsert_canary_session,
                        canary_hit.session_hash,
                        tarpit_depth=canary_hit.tarpit_depth,
                        increment_depth=(CANARY_MODE == "tarpit"),
                        repaired_canary=canary_hit.repaired_canary,
                        ua_hash=ua_hash,
                    )
            except psycopg.Error:
                decision = "degraded"

            if decision != "degraded":
                if CANARY_MODE == "enforce":
                    return report(
                        JSONResponse({"blocked_by": "canary"}, 403),
                        "canary",
                        shadow=shadow,
                        canary_signal=canary_hit.signal,
                        stealth=CANARY_STEALTH,
                    )
                if CANARY_MODE == "tarpit":
                    if canary_hit.verified and canary_hit.session_hash:
                        try:
                            template_override = await run_in_threadpool(
                                history.fetch_canary_template, norm_path
                            )
                        except psycopg.Error:
                            template_override = None
                        await asyncio.sleep(
                            tarpit.tarpit_delay_seconds(canary_hit.session_hash, session_depth)
                        )
                        t_status, t_headers, t_body = tarpit.build_tarpit_response(
                            canary_hit.session_hash,
                            norm_path,
                            depth=session_depth,
                            template_override=template_override,
                            token=canary_hit.token,
                        )
                        return report(
                            Response(t_body, status_code=t_status, headers=t_headers),
                            "canary",
                            shadow=shadow,
                            canary_signal=canary_hit.signal,
                            stealth=CANARY_STEALTH,
                        )
                    return report(
                        JSONResponse({"error": "not found"}, 404),
                        "canary",
                        shadow=shadow,
                        canary_signal=canary_hit.signal,
                        stealth=CANARY_STEALTH,
                    )
                if CANARY_MODE == "alert":
                    canary_signal = canary_hit.signal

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

    if canary_active and not stopped and decision != "degraded":
        response = _apply_response_lure(response, method=request.method)

    return report(
        response,
        decision,
        counts,
        shadow=shadow,
        canary_signal=canary_signal,
        stealth=CANARY_STEALTH and canary_signal is not None,
    )
