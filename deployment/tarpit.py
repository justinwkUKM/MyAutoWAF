"""Phase 2 deterministic stateful tarpit (zero-LLM inline, stdlib-only).

Generates bounded, deterministic decoy JSON/HTML trees seeded by a verified
`session_hash` and `depth`, with strict depth caps, `X-Robots-Tag: noindex, nofollow`,
`Cache-Control: no-store`, optional pre-validated `canary_templates` override,
and bounded deterministic pacing jitter.
"""

from __future__ import annotations

import hashlib
import html
import json
import random
import re
from typing import Any, Mapping

MAX_TARPIT_BYTES = 4096
MIN_DELAY_SECONDS = 0.08
MAX_DELAY_SECONDS = 0.25

_CANARY_NODE_RE = re.compile(r"^/_canary/([^/]+)")
_SAFE_NODE_RE = re.compile(r"[^A-Za-z0-9._-]")
_CRLF_RE = re.compile(r"[\r\n]")

_CATALOG_ADJ = (
    "archived",
    "legacy",
    "regional",
    "staged",
    "deprecated",
    "snapshot",
    "reconciled",
    "readonly",
)
_CATALOG_NOUN = (
    "ledger",
    "manifest",
    "inventory",
    "catalog",
    "export",
    "shard",
    "index",
    "batch",
)


def _normalize_path(path: str) -> str:
    clean = path.split("?", 1)[0].strip()
    if not clean:
        return "/"
    return clean if clean.startswith("/") else f"/{clean}"


def _extract_node_id(session_hash: str, path: str, token: str | None) -> str:
    if token:
        cleaned = _SAFE_NODE_RE.sub("", token)
        if cleaned:
            return cleaned
    match = _CANARY_NODE_RE.match(_normalize_path(path))
    if match:
        cleaned = _SAFE_NODE_RE.sub("", match.group(1))
        if cleaned:
            return cleaned
    return _SAFE_NODE_RE.sub("", session_hash)[:16] or "session"


def _base_headers(content_type: str) -> dict[str, str]:
    return {
        "Content-Type": content_type,
        "X-Robots-Tag": "noindex, nofollow",
        "Cache-Control": "no-store",
    }


def _bound_bytes(payload: bytes, limit: int = MAX_TARPIT_BYTES - 1) -> bytes:
    """Ensure tarpit payloads stay strictly under `MAX_TARPIT_BYTES`."""
    if len(payload) <= limit:
        return payload
    return payload[:limit]


def _render_template_override(template: Mapping[str, Any]) -> tuple[int, dict[str, str], bytes]:
    raw_status = template.get("status", 200)
    try:
        status = int(raw_status)
    except (TypeError, ValueError):
        status = 200
    if not (200 <= status <= 599):
        status = 200

    headers: dict[str, str] = {}
    raw_headers = template.get("headers")
    if isinstance(raw_headers, Mapping):
        for k, v in raw_headers.items():
            ks, vs = str(k).strip(), str(v).strip()
            if ks and not _CRLF_RE.search(ks) and not _CRLF_RE.search(vs):
                headers[ks] = vs

    # Enforce required safety headers regardless of template content.
    for existing in [k for k in headers if k.lower() in ("x-robots-tag", "cache-control", "content-length")]:
        del headers[existing]
    headers.setdefault("Content-Type", "application/json; charset=utf-8")
    headers["X-Robots-Tag"] = "noindex, nofollow"
    headers["Cache-Control"] = "no-store"

    raw_body = template.get("body", "")
    if isinstance(raw_body, bytes):
        body_bytes = raw_body
    elif isinstance(raw_body, str):
        body_bytes = raw_body.encode("utf-8", errors="replace")
    else:
        body_bytes = json.dumps(raw_body, separators=(",", ":")).encode("utf-8")

    return status, headers, _bound_bytes(body_bytes)


def _wants_json(norm_path: str) -> bool:
    return (
        norm_path.endswith(".json")
        or norm_path.startswith("/api/")
        or norm_path.startswith("/internal/")
    )


def build_tarpit_response(
    session_hash: str,
    path: str,
    depth: int,
    max_depth: int = 8,
    template_override: Mapping[str, Any] | None = None,
    token: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Build a deterministic, bounded tarpit response seeded by `session_hash` + `depth`.

    - Always sets `X-Robots-Tag: noindex, nofollow` and `Cache-Control: no-store`.
    - Keeps response body strictly under 4 KB (`MAX_TARPIT_BYTES`).
    - Fails closed to HTTP 429 once `depth >= max_depth`.
    - Serves a pre-validated `template_override` from `canary_templates` when supplied.
    """
    safe_depth = max(0, int(depth))
    safe_max = max(0, int(max_depth))

    if safe_depth >= safe_max:
        headers = _base_headers("application/json; charset=utf-8")
        headers["Retry-After"] = "60"
        body = json.dumps(
            {
                "error": "rate_limit_exceeded",
                "depth_limit": safe_max,
                "retry_after": 60,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        return 429, headers, body

    if template_override is not None:
        return _render_template_override(template_override)

    norm_path = _normalize_path(path)
    node_id = _extract_node_id(session_hash, norm_path, token)
    seed_digest = hashlib.sha256(f"{session_hash}:{safe_depth}:{norm_path}".encode("utf-8")).digest()
    rng = random.Random(int.from_bytes(seed_digest[:8], "big"))

    next_depth = safe_depth + 1
    next_path = f"/_canary/{node_id}/page/{next_depth}"
    item_count = rng.randint(3, 5)

    entries: list[dict[str, str]] = []
    for idx in range(item_count):
        adj = rng.choice(_CATALOG_ADJ)
        noun = rng.choice(_CATALOG_NOUN)
        shard = hashlib.sha256(f"{session_hash}:{safe_depth}:{idx}".encode("utf-8")).hexdigest()[:10]
        entries.append(
            {
                "id": f"{adj}-{noun}-{safe_depth}-{idx}",
                "title": f"{adj.title()} {noun.title()} #{safe_depth}.{idx}",
                "checksum": shard,
                "href": f"{next_path}?shard={shard}",
            }
        )

    if _wants_json(norm_path):
        payload = {
            "page": safe_depth,
            "has_more": next_depth < safe_max,
            "next_page": next_path,
            "items": entries,
        }
        body = _bound_bytes(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        return 200, _base_headers("application/json; charset=utf-8"), body

    list_items = "".join(
        f'<li><a href="{html.escape(item["href"], quote=True)}">'
        f'{html.escape(item["title"])}</a> '
        f'<code>{html.escape(item["checksum"])}</code></li>'
        for item in entries
    )
    html_doc = (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="robots" content="noindex, nofollow">'
        f"<title>Diagnostic Archive Page {safe_depth}</title></head>"
        f"<body><h1>Diagnostic Archive — Page {safe_depth}</h1>"
        f"<ul>{list_items}</ul>"
        f'<p><a href="{html.escape(next_path, quote=True)}">Next page ({next_depth})</a></p>'
        "</body></html>\n"
    )
    body = _bound_bytes(html_doc.encode("utf-8"))
    return 200, _base_headers("text/html; charset=utf-8"), body


def tarpit_delay_seconds(session_hash: str, depth: int) -> float:
    """Return deterministic bounded pacing jitter in `[0.08, 0.25]` seconds."""
    digest = hashlib.sha256(f"delay:{session_hash}:{int(depth)}".encode("utf-8")).digest()
    fraction = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    delay = MIN_DELAY_SECONDS + fraction * (MAX_DELAY_SECONDS - MIN_DELAY_SECONDS)
    return round(min(MAX_DELAY_SECONDS, max(MIN_DELAY_SECONDS, delay)), 4)
