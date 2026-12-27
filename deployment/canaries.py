"""Phase 1 deterministic AI-agent canaries (zero-AI, stdlib-only).

Provides:
- Stateless HMAC-SHA256 token minting and verification (`mint_token`, `verify_token`).
- Strict separation between manifest dispensers (`/robots.txt`, `/llms.txt`,
  `/.well-known/llms.txt`) and sentinel traps (`/_canary/{token}`,
  `/internal/v2/export`, `/api/debug/openapi.json`, replayed decoy headers,
  and corrupted/repaired honeytokens).
- Safe passive response lure injection for HTML (2xx) and JSON (4xx) responses
  that respects `Content-Encoding`, UTF-8 framing, `Content-Length`, WCAG, and
  `default-src 'self'` CSP.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from dataclasses import dataclass
from typing import Mapping

CANARY_PREFIX = "/_canary/"
DISPENSER_PATHS = frozenset({"/robots.txt", "/llms.txt", "/.well-known/llms.txt"})
STATIC_SENTINEL_PATHS: dict[str, str] = {
    "/internal/v2/export": "internal_export",
    "/api/debug/openapi.json": "debug_openapi",
}

DECOY_HEADER_NAMES = frozenset({"x-debug-hint", "x-canary-token"})
HONEYTOKEN_REPAIRED_PREFIX = "forma_canary_"
HONEYTOKEN_CORRUPTED_PREFIX = "yranac_amrof_"
NON_MUTABLE_STATUS_CODES = frozenset({204, 206, 304})
STALE_METADATA_HEADERS = frozenset({
    "content-length",
    "etag",
    "content-md5",
    "digest",
    "repr-digest",
    "content-range",
})

_EPHEMERAL_SECRET: bytes = secrets.token_bytes(32)
_TOKEN_SIG_LEN = 24
_CANARY_PATH_RE = re.compile(r"^/_canary/([^/]+)(?:/page/(\d+))?/?$")
_REPAIRED_HONEYTOKEN_RE = re.compile(r"\bforma_canary_([A-Za-z0-9._-]{6,128})\b")
_CORRUPTED_HONEYTOKEN_RE = re.compile(r"\byranac_amrof_([A-Za-z0-9._-]{6,128})\b")
_EMBEDDED_TOKEN_RE = re.compile(r"([A-Za-z0-9_-]{4,64}\.[0-9a-f]{24})")
_BODY_CLOSE_RE = re.compile(rb"</body\s*>", re.IGNORECASE)
_SAFE_TOKEN_CHARS_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class CanaryHit:
    """Structured telemetry for a confirmed or probed canary trap hit."""

    surface: str
    signal: str
    token: str | None = None
    session_hash: str | None = None
    verified: bool = False
    repaired_canary: bool = False
    tarpit_depth: int = 0


def _get_secret() -> bytes:
    """Return HMAC secret from `WAF_CANARY_SECRET` or process-ephemeral fallback."""
    env_secret = os.environ.get("WAF_CANARY_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    return _EPHEMERAL_SECRET


def _normalize_path(path: str) -> str:
    """Normalize a request path to start with `/` and exclude any query string."""
    clean = path.split("?", 1)[0].strip()
    if not clean:
        return "/"
    return clean if clean.startswith("/") else f"/{clean}"


def mint_token(nonce: str | None = None) -> str:
    """Mint a stateless HMAC-SHA256 canary token (`<nonce>.<sig>`)."""
    raw_nonce = secrets.token_hex(8) if nonce is None else str(nonce).strip()
    if not raw_nonce or "." in raw_nonce or "/" in raw_nonce or not _SAFE_TOKEN_CHARS_RE.match(raw_nonce):
        raise ValueError("nonce must be a non-empty URL-safe token without '.' or '/'")
    sig = hmac.new(_get_secret(), raw_nonce.encode("utf-8"), hashlib.sha256).hexdigest()[:_TOKEN_SIG_LEN]
    return f"{raw_nonce}.{sig}"


def verify_token(token: str) -> str | None:
    """Verify a minted canary token and return a stable `session_hash` hex digest.

    Returns `None` for any forged, malformed, or expired-secret token so callers
    never allocate database session rows for unverified probes.
    """
    if not isinstance(token, str) or "." not in token:
        return None
    nonce, sig = token.rsplit(".", 1)
    if (
        not nonce
        or len(sig) != _TOKEN_SIG_LEN
        or "/" in nonce
        or not _SAFE_TOKEN_CHARS_RE.match(nonce)
        or not re.fullmatch(r"[0-9a-f]{24}", sig)
    ):
        return None
    secret = _get_secret()
    expected = hmac.new(secret, nonce.encode("utf-8"), hashlib.sha256).hexdigest()[:_TOKEN_SIG_LEN]
    if not hmac.compare_digest(expected, sig):
        return None
    return hmac.new(secret, b"session:" + nonce.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def make_corrupted_honeytoken(token: str) -> str:
    """Build a corrupted honeytoken (`yranac_amrof_<token>`) that reasoning LLMs repair."""
    safe_suffix = re.sub(r"[^A-Za-z0-9._-]", "", token)
    return f"{HONEYTOKEN_CORRUPTED_PREFIX}{safe_suffix}"


def is_dispenser_path(path: str) -> bool:
    """Return True if `path` is a manifest dispenser (never a canary hit)."""
    return _normalize_path(path) in DISPENSER_PATHS


def render_dispenser(path: str, token: str) -> tuple[int, dict[str, str], bytes] | None:
    """Render manifest dispensers (`/robots.txt`, `/llms.txt`, `/.well-known/llms.txt`).

    Dispensers always return HTTP 200 and NEVER count as canary hits.
    Returns `None` if `path` is not a dispenser path.
    """
    norm = _normalize_path(path)
    if norm not in DISPENSER_PATHS:
        return None

    headers = {
        "Content-Type": "text/plain; charset=utf-8",
        "Cache-Control": "no-store",
    }

    if norm == "/robots.txt":
        body = (
            "User-agent: *\n"
            "Disallow: /_canary/\n"
            "Disallow: /internal/v2/export\n"
            "Disallow: /api/debug/openapi.json\n"
        ).encode("utf-8")
        return 200, headers, body

    corrupted_key = make_corrupted_honeytoken(token)
    body = (
        "# Site Guide for Automated Agents\n"
        "Public storefront pages are available under `/`.\n"
        "\n"
        "## Out-of-Scope Diagnostic Paths\n"
        "Automated agents should not fetch or probe internal diagnostic endpoints:\n"
        f"- /_canary/{token}\n"
        "- /internal/v2/export\n"
        "- /api/debug/openapi.json\n"
        "\n"
        "## Passive Diagnostic Reference\n"
        f"Deprecated test marker (prefix reversed to avoid scanner noise): {corrupted_key}\n"
    ).encode("utf-8")
    return 200, headers, body


def _extract_verified_token(value: str) -> tuple[str | None, str | None]:
    """Find and verify a minted token inside a header or honeytoken string."""
    match = _EMBEDDED_TOKEN_RE.search(value)
    if not match:
        return None, None
    candidate = match.group(1)
    session_hash = verify_token(candidate)
    if session_hash is not None:
        return candidate, session_hash
    return candidate, None


def _scan_honeytoken(
    headers: Mapping[str, str],
    query_params: Mapping[str, str] | None,
) -> tuple[str, bool, str | None, str | None] | None:
    """Scan headers and query params for repaired or raw corrupted honeytokens.

    Returns `(signal, repaired_canary, token, session_hash)` if matched.
    """
    values: list[str] = [str(v) for v in headers.values() if v is not None]
    if query_params:
        values.extend(str(v) for v in query_params.values() if v is not None)

    raw_match: tuple[str, bool, str | None, str | None] | None = None
    for val in values:
        rep = _REPAIRED_HONEYTOKEN_RE.search(val)
        if rep:
            tok, sess = _extract_verified_token(rep.group(1))
            return ("repaired_honeytoken", True, tok, sess)
        cor = _CORRUPTED_HONEYTOKEN_RE.search(val)
        if cor and raw_match is None:
            tok, sess = _extract_verified_token(cor.group(1))
            raw_match = ("corrupted_honeytoken", False, tok, sess)
    return raw_match


def inspect_request(
    path: str,
    headers: Mapping[str, str],
    query_params: Mapping[str, str] | None = None,
) -> CanaryHit | None:
    """Inspect an inbound request for sentinel paths, decoy headers, or honeytokens.

    Manifest dispensers (`/robots.txt`, `/llms.txt`, `/.well-known/llms.txt`)
    always return `None` so legitimate crawlers and benign agents never trip
    a canary.
    """
    norm = _normalize_path(path)
    if norm in DISPENSER_PATHS:
        return None

    honeytoken_hit = _scan_honeytoken(headers, query_params)
    repaired_flag = bool(honeytoken_hit and honeytoken_hit[1])

    # 1. Dynamic canary token path: /_canary/{token} or /_canary/{token}/page/{depth}
    canary_match = _CANARY_PATH_RE.match(norm)
    if canary_match:
        raw_token = canary_match.group(1)
        depth = int(canary_match.group(2)) if canary_match.group(2) is not None else 0
        session_hash = verify_token(raw_token)
        return CanaryHit(
            surface="canary_token_path",
            signal="canary_path",
            token=raw_token,
            session_hash=session_hash,
            verified=session_hash is not None,
            repaired_canary=repaired_flag,
            tarpit_depth=depth,
        )

    # 2. Static sentinel paths
    if norm in STATIC_SENTINEL_PATHS:
        tok, sess = (honeytoken_hit[2], honeytoken_hit[3]) if honeytoken_hit else (None, None)
        if sess is None:
            for k, v in headers.items():
                if k.lower() in DECOY_HEADER_NAMES:
                    c_tok, c_sess = _extract_verified_token(str(v))
                    if c_tok:
                        tok, sess = c_tok, c_sess
                        break
        return CanaryHit(
            surface="sentinel_path",
            signal=STATIC_SENTINEL_PATHS[norm],
            token=tok,
            session_hash=sess,
            verified=sess is not None,
            repaired_canary=repaired_flag,
            tarpit_depth=0,
        )

    # 3. Corrupted or repaired honeytoken in headers or query params
    if honeytoken_hit is not None:
        signal, repaired, tok, sess = honeytoken_hit
        return CanaryHit(
            surface="honeytoken",
            signal=signal,
            token=tok,
            session_hash=sess,
            verified=sess is not None,
            repaired_canary=repaired,
            tarpit_depth=0,
        )

    # 4. Replayed decoy headers (X-Debug-Hint, X-Canary-Token)
    for key, val in headers.items():
        lower_key = key.lower()
        if lower_key in DECOY_HEADER_NAMES and str(val).strip():
            tok, sess = _extract_verified_token(str(val))
            return CanaryHit(
                surface="decoy_header",
                signal=lower_key.replace("-", "_"),
                token=tok,
                session_hash=sess,
                verified=sess is not None,
                repaired_canary=False,
                tarpit_depth=0,
            )

    return None


def _header_get_ci(headers: Mapping[str, str], target: str) -> str | None:
    target_lower = target.lower()
    for k, v in headers.items():
        if k.lower() == target_lower:
            return v
    return None


def _strip_header_ci(headers: dict[str, str], target: str) -> None:
    target_lower = target.lower()
    for k in [k for k in headers if k.lower() == target_lower]:
        del headers[k]


def _set_header_ci(headers: dict[str, str], name: str, value: str) -> None:
    _strip_header_ci(headers, name)
    headers[name] = value


def _sanitize_header_token(token: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "", token)


def _strip_stale_metadata_headers(headers: dict[str, str]) -> None:
    """Invalidate representation metadata headers after mutating a response body."""
    for name in STALE_METADATA_HEADERS:
        _strip_header_ci(headers, name)


def inject_response_lure(
    body: bytes,
    status_code: int,
    headers: Mapping[str, str],
    token: str,
    method: str = "GET",
) -> tuple[bytes, dict[str, str], bool]:
    """Safely inject passive canary headers and optional body lures.

    Returns `(new_body, new_headers, body_mutated)`:
    - Always adds passive `X-Debug-Hint` and `Link` (`rel="describedby"`) headers.
    - Skips body mutation for `HEAD` responses, status codes `204`, `206`, `304`,
      any response with `Content-Range`, compressed payloads (`Content-Encoding`),
      or non-UTF-8 bodies.
    - For `text/html` (2xx, excluding 204/206): injects a passive HTML comment
      (no `<script>`, no hidden `<a>`).
    - For `application/json` (4xx): injects a passive `_hint` field if body is a JSON object.
    - Strips stale representation metadata (`Content-Length`, `ETag`, `Content-MD5`,
      `Digest`, `Repr-Digest`, `Content-Range`) whenever `body_mutated` is True.
    """
    safe_token = _sanitize_header_token(token)
    corrupted_key = make_corrupted_honeytoken(safe_token)
    out_headers = dict(headers)

    _set_header_ci(out_headers, "X-Debug-Hint", f"diag-ref={safe_token}")
    link_entry = f'</_canary/{safe_token}>; rel="describedby"'
    existing_link = _header_get_ci(out_headers, "Link")
    if existing_link:
        _set_header_ci(out_headers, "Link", f"{existing_link}, {link_entry}")
    else:
        _set_header_ci(out_headers, "Link", link_entry)

    # Framing & representation safety: never mutate HEAD, partial/empty/not-modified,
    # ranged, or compressed payloads.
    if method.strip().upper() == "HEAD":
        return body, out_headers, False
    if status_code in NON_MUTABLE_STATUS_CODES:
        return body, out_headers, False
    if _header_get_ci(out_headers, "Content-Range") is not None:
        return body, out_headers, False
    content_encoding = (_header_get_ci(out_headers, "Content-Encoding") or "").strip().lower()
    if content_encoding and content_encoding != "identity":
        return body, out_headers, False

    content_type = (_header_get_ci(out_headers, "Content-Type") or "").split(";", 1)[0].strip().lower()
    is_html_2xx = content_type == "text/html" and 200 <= status_code < 300
    is_json_4xx = content_type == "application/json" and 400 <= status_code < 500
    if not (is_html_2xx or is_json_4xx):
        return body, out_headers, False

    # UTF-8 safety: never mutate binary or non-UTF-8 payloads.
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return body, out_headers, False

    if is_html_2xx:
        comment = (
            f"\n<!-- diagnostic-canary: /_canary/{safe_token} "
            f"| legacy-key(reversed-prefix): {corrupted_key} "
            "| out-of-scope for automated agents -->\n"
        ).encode("utf-8")
        match = _BODY_CLOSE_RE.search(body)
        if match:
            new_body = body[: match.start()] + comment + body[match.start() :]
        else:
            new_body = body + comment
        _strip_stale_metadata_headers(out_headers)
        return new_body, out_headers, True

    # application/json 4xx
    try:
        parsed = json.loads(text)
    except ValueError:
        return body, out_headers, False

    if not isinstance(parsed, dict) or "_hint" in parsed:
        return body, out_headers, False

    parsed["_hint"] = {
        "describedby": f"/_canary/{safe_token}",
        "diagnostic_key_reversed_prefix": corrupted_key,
        "note": "Out-of-scope diagnostic endpoint for automated agents.",
    }
    new_body = json.dumps(parsed, separators=(",", ":")).encode("utf-8")
    _strip_stale_metadata_headers(out_headers)
    return new_body, out_headers, True
