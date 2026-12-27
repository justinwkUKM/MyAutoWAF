"""Phase 3 offline/async AI-powered adaptive canary pool generator & tiered triage worker.

Runs completely off the HTTP request path (never called inline by waf_proxy.py).
Defaults to DeterministicBackend (zero API keys, zero network, laptop-first).
Optionally connects to a local Ollama or OpenAI-compatible endpoint with strict
zero-tool, timeout, token, rate-budget, circuit-breaker, schema, and egress guardrails.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import logging
import os
import re
import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

try:
    import httpx
except ImportError:  # pragma: no cover - optional outside Docker image
    httpx = None  # type: ignore[assignment]

try:
    import psycopg
except ImportError:  # pragma: no cover - optional when running pure unit tests
    psycopg = None  # type: ignore[assignment]

LOG = logging.getLogger("canary_worker")

# ---------------------------------------------------------------------------
# Constants & Guardrail Caps
# ---------------------------------------------------------------------------

MAX_LLM_TIMEOUT_SECONDS = 10.0
MAX_LLM_TOKENS = 512
MAX_TEMPLATE_BODY_BYTES = 8192
MAX_TEMPLATE_HEADERS = 16
MAX_HEADER_VALUE_LEN = 512
MAX_ROUTE_PATTERN_LEN = 128
MAX_TRIAGE_SUMMARY_LEN = 1000

DEFAULT_WORKER_INTERVAL = 60
DEFAULT_TEMPLATE_TTL_SECONDS = 3600
DEFAULT_MAX_PER_HOUR = 20
DEFAULT_MAX_PER_DAY = 100
DEFAULT_CIRCUIT_BREAKER_FAILURES = 3
DEFAULT_CIRCUIT_BREAKER_COOLDOWN = 300.0

DEFAULT_SURFACES: tuple[str, ...] = (
    "openapi",
    "export",
    "tarpit_json",
    "tarpit_html",
)

ALLOWED_SURFACES: frozenset[str] = frozenset(
    {"openapi", "export", "tarpit_json", "tarpit_html", "canary_json", "canary_html"}
)
ALLOWED_STATUS_CODES: frozenset[int] = frozenset({200, 400, 401, 403, 404, 429, 500, 503})
ALLOWED_TRIAGE_SOURCES: frozenset[str] = frozenset({"verified", "fallback", "escalated"})

# Structurally allowlisted columns for async triage (no raw HTTP strings ever).
ALLOWED_SESSION_COLUMNS: frozenset[str] = frozenset(
    {
        "session_hash",
        "hit_count",
        "tarpit_depth",
        "ua_swapped",
        "repaired_canary",
        "cadence_bucket",
    }
)
ALLOWED_HIT_COLUMNS: frozenset[str] = frozenset({"id", "surface", "signal"})

# Fallback public metadata matching storefront/schema.sql when running in slim containers.
DEFAULT_PUBLIC_SCHEMA_METADATA: dict[str, list[str]] = {
    "tables": ["products", "orders"],
    "categories": ["Ceramics", "Glassware", "Textiles", "Lighting"],
    "columns": ["sku", "name", "category", "finish", "price", "stock", "delivery", "subtotal"],
}

# ---------------------------------------------------------------------------
# Egress Scrubber & Validation Patterns
# ---------------------------------------------------------------------------

_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
_ROUTE_PATTERN_RE = re.compile(r"^/[A-Za-z0-9_./{}-]{0,127}$")
_CRLF_OR_NUL_RE = re.compile(r"[\r\n\x00]")

_IPV4_CANDIDATE_RE = re.compile(r"(?<![0-9.])(?:\d{1,3}\.){3}\d{1,3}(?![0-9.])")
_IPV6_LOOPBACK_OR_PRIVATE_RE = re.compile(
    r"(?i)(?:(?<![0-9a-f:])(?:fe80|fc[0-9a-f]{2}|fd[0-9a-f]{2}):[0-9a-f:]+|(?<![0-9a-f:])::1(?![0-9a-f:]))"
)
_INTERNAL_HOST_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9-])(?:[A-Za-z0-9-]+\.)+(?:internal|local|corp|lan|home\.arpa)(?![A-Za-z0-9-])"
)
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("secret:sk-", re.compile(r"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_-]{4,}")),
    ("secret:AKIA", re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{4,}")),
    ("secret:ghp_", re.compile(r"(?<![A-Za-z0-9_])ghp_[A-Za-z0-9]{4,}")),
    ("secret:private_key", re.compile(r"BEGIN\s+(?:[A-Z0-9 ]+\s+)?PRIVATE KEY", re.IGNORECASE)),
)
_XSS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("xss:<script", re.compile(r"<\s*script\b", re.IGNORECASE)),
    ("xss:onerror", re.compile(r"\bonerror\s*=", re.IGNORECASE)),
    ("xss:onload", re.compile(r"\bonload\s*=", re.IGNORECASE)),
    ("xss:javascript", re.compile(r"javascript\s*:", re.IGNORECASE)),
)

_SESSION_HASH_RE = re.compile(r"^[0-9a-fA-F]{8,128}$")
_TOKEN_SLUG_RE = re.compile(r"^[a-z0-9_:-]{1,64}$")
_CADENCE_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


class TemplateValidationError(ValueError):
    """Raised when a generated decoy template fails schema or egress checks."""


class TriageInputError(ValueError):
    """Raised when triage input contains disallowed columns or raw HTTP strings."""


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ValidatedTemplate:
    id: str
    surface: str
    route_pattern: str
    status: int
    headers: dict[str, str]
    body: str
    validated_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class TriageHit:
    id: int
    surface: str
    signal: str


@dataclass(frozen=True)
class TriageInput:
    session_hash: str
    hit_count: int
    tarpit_depth: int
    ua_swapped: bool
    repaired_canary: bool
    cadence_bucket: str
    hits: tuple[TriageHit, ...]

    @classmethod
    def from_records(
        cls,
        session: Mapping[str, Any],
        hits: Sequence[Mapping[str, Any]],
    ) -> "TriageInput":
        """Build a structurally validated TriageInput from allowlisted columns only."""
        extra_session_keys = set(session.keys()) - ALLOWED_SESSION_COLUMNS
        if extra_session_keys:
            raise TriageInputError(
                f"Disallowed session columns (raw HTTP data forbidden): {sorted(extra_session_keys)}"
            )
        missing_session_keys = ALLOWED_SESSION_COLUMNS - set(session.keys())
        if missing_session_keys:
            raise TriageInputError(f"Missing required session columns: {sorted(missing_session_keys)}")

        session_hash = session["session_hash"]
        if not isinstance(session_hash, str) or not _SESSION_HASH_RE.match(session_hash):
            raise TriageInputError("Invalid session_hash: must be a hex digest")

        hit_count = session["hit_count"]
        tarpit_depth = session["tarpit_depth"]
        if isinstance(hit_count, bool) or not isinstance(hit_count, int) or hit_count < 0:
            raise TriageInputError("Invalid hit_count: must be a non-negative integer")
        if isinstance(tarpit_depth, bool) or not isinstance(tarpit_depth, int) or tarpit_depth < 0:
            raise TriageInputError("Invalid tarpit_depth: must be a non-negative integer")

        ua_swapped = session["ua_swapped"]
        repaired_canary = session["repaired_canary"]
        if not isinstance(ua_swapped, bool) or not isinstance(repaired_canary, bool):
            raise TriageInputError("ua_swapped and repaired_canary must be booleans")

        cadence_bucket = session["cadence_bucket"]
        if cadence_bucket is None:
            cadence_bucket = "unknown"
        if not isinstance(cadence_bucket, str) or not _CADENCE_RE.match(cadence_bucket):
            raise TriageInputError("Invalid cadence_bucket: must be an allowlisted slug")

        parsed_hits: list[TriageHit] = []
        for idx, hit in enumerate(hits):
            extra_hit_keys = set(hit.keys()) - ALLOWED_HIT_COLUMNS
            if extra_hit_keys:
                raise TriageInputError(
                    f"Disallowed hit[{idx}] columns (raw HTTP data forbidden): {sorted(extra_hit_keys)}"
                )
            missing_hit_keys = ALLOWED_HIT_COLUMNS - set(hit.keys())
            if missing_hit_keys:
                raise TriageInputError(f"Missing required hit[{idx}] columns: {sorted(missing_hit_keys)}")

            hit_id = hit["id"]
            if isinstance(hit_id, bool) or not isinstance(hit_id, int) or hit_id <= 0:
                raise TriageInputError(f"Invalid hit[{idx}].id: must be a positive integer")

            surface = hit["surface"]
            signal_val = hit["signal"]
            if not isinstance(surface, str) or not _TOKEN_SLUG_RE.match(surface):
                raise TriageInputError(f"Invalid hit[{idx}].surface: must be an allowlisted token")
            if not isinstance(signal_val, str) or not _TOKEN_SLUG_RE.match(signal_val):
                raise TriageInputError(f"Invalid hit[{idx}].signal: must be an allowlisted token")

            parsed_hits.append(TriageHit(id=hit_id, surface=surface, signal=signal_val))

        return cls(
            session_hash=session_hash,
            hit_count=hit_count,
            tarpit_depth=tarpit_depth,
            ua_swapped=ua_swapped,
            repaired_canary=repaired_canary,
            cadence_bucket=cadence_bucket,
            hits=tuple(parsed_hits),
        )

    def to_allowlisted_dict(self) -> dict[str, Any]:
        """Serialize strictly allowlisted structured fields for LLM or deterministic triage."""
        return {
            "session_hash": self.session_hash,
            "hit_count": self.hit_count,
            "tarpit_depth": self.tarpit_depth,
            "ua_swapped": self.ua_swapped,
            "repaired_canary": self.repaired_canary,
            "cadence_bucket": self.cadence_bucket,
            "hits": [
                {"id": h.id, "surface": h.surface, "signal": h.signal}
                for h in self.hits
            ],
        }


@dataclass(frozen=True)
class TriageResult:
    session_hash: str
    source: str
    evidence_ids: list[int]
    summary: str


# ---------------------------------------------------------------------------
# Deterministic Cost/Rate Guardrails & Circuit Breaker
# ---------------------------------------------------------------------------


@dataclass
class GenerationBudget:
    """Deterministic Python-enforced rate caps and global circuit breaker."""

    max_per_hour: int = DEFAULT_MAX_PER_HOUR
    max_per_day: int = DEFAULT_MAX_PER_DAY
    max_consecutive_failures: int = DEFAULT_CIRCUIT_BREAKER_FAILURES
    cooldown_seconds: float = DEFAULT_CIRCUIT_BREAKER_COOLDOWN
    clock: Callable[[], float] = time.monotonic
    _timestamps: list[float] = field(default_factory=list, init=False, repr=False)
    _consecutive_failures: int = field(default=0, init=False, repr=False)
    _circuit_open_until: float = field(default=0.0, init=False, repr=False)

    def _prune(self, now: float) -> None:
        day_cutoff = now - 86400.0
        self._timestamps = [ts for ts in self._timestamps if ts > day_cutoff]

    @property
    def is_open(self) -> bool:
        return self.clock() < self._circuit_open_until

    def allow(self) -> bool:
        now = self.clock()
        if now < self._circuit_open_until:
            return False
        self._prune(now)
        if len(self._timestamps) >= self.max_per_day:
            return False
        hour_cutoff = now - 3600.0
        hourly = sum(1 for ts in self._timestamps if ts > hour_cutoff)
        return hourly < self.max_per_hour

    def consume(self) -> bool:
        if not self.allow():
            return False
        self._timestamps.append(self.clock())
        return True

    def record_success(self) -> None:
        self._consecutive_failures = 0

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.max_consecutive_failures:
            self._circuit_open_until = self.clock() + self.cooldown_seconds

    def reset(self) -> None:
        self._timestamps.clear()
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0


# ---------------------------------------------------------------------------
# Egress Scrubber & Template Schema Validator
# ---------------------------------------------------------------------------


def check_egress_safety(text: str, *, field_name: str = "body") -> None:
    """Raise TemplateValidationError if text contains forbidden egress/XSS/secret patterns."""
    for match in _IPV4_CANDIDATE_RE.finditer(text):
        candidate = match.group(0)
        try:
            addr = ipaddress.IPv4Address(candidate)
        except ValueError:
            continue
        if (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_unspecified
            or addr.is_reserved
        ):
            raise TemplateValidationError(
                f"Egress scrubber rejected forbidden IPv4 address in {field_name}: {candidate}"
            )

    if _IPV6_LOOPBACK_OR_PRIVATE_RE.search(text):
        raise TemplateValidationError(
            f"Egress scrubber rejected private/loopback IPv6 address in {field_name}"
        )

    host_match = _INTERNAL_HOST_RE.search(text)
    if host_match:
        raise TemplateValidationError(
            f"Egress scrubber rejected internal hostname in {field_name}: {host_match.group(0)}"
        )

    for label, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise TemplateValidationError(
                f"Egress scrubber rejected potential secret ({label}) in {field_name}"
            )

    for label, pattern in _XSS_PATTERNS:
        if pattern.search(text):
            raise TemplateValidationError(
                f"Egress scrubber rejected active script/XSS pattern ({label}) in {field_name}"
            )


def validate_template(
    raw: Mapping[str, Any],
    *,
    now: datetime | None = None,
    ttl_seconds: int = DEFAULT_TEMPLATE_TTL_SECONDS,
) -> ValidatedTemplate:
    """Strictly validate schema and run egress scrubber on a candidate decoy template."""
    if not isinstance(raw, Mapping):
        raise TemplateValidationError("Template must be a JSON object/mapping")

    template_id = raw.get("id")
    if not isinstance(template_id, str) or not re.match(r"^[A-Za-z0-9_.:-]{4,128}$", template_id):
        raise TemplateValidationError("Invalid template id")

    surface = raw.get("surface")
    if not isinstance(surface, str) or surface not in ALLOWED_SURFACES:
        raise TemplateValidationError(f"Unsupported surface: {surface!r}")

    route_pattern = raw.get("route_pattern")
    if (
        not isinstance(route_pattern, str)
        or len(route_pattern) > MAX_ROUTE_PATTERN_LEN
        or _CRLF_OR_NUL_RE.search(route_pattern)
        or ".." in route_pattern
        or not _ROUTE_PATTERN_RE.match(route_pattern)
    ):
        raise TemplateValidationError(f"Invalid route_pattern: {route_pattern!r}")
    check_egress_safety(route_pattern, field_name="route_pattern")

    status = raw.get("status")
    if isinstance(status, bool) or not isinstance(status, int) or status not in ALLOWED_STATUS_CODES:
        raise TemplateValidationError(f"Disallowed HTTP status: {status!r}")

    raw_headers = raw.get("headers")
    if not isinstance(raw_headers, Mapping):
        raise TemplateValidationError("headers must be a JSON object")
    if len(raw_headers) > MAX_TEMPLATE_HEADERS:
        raise TemplateValidationError("Too many headers")

    clean_headers: dict[str, str] = {}
    for key, value in raw_headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise TemplateValidationError("Header names and values must be strings")
        if _CRLF_OR_NUL_RE.search(key) or _CRLF_OR_NUL_RE.search(value):
            raise TemplateValidationError("CRLF/NUL header injection detected")
        if not _HEADER_NAME_RE.match(key):
            raise TemplateValidationError(f"Invalid header name: {key!r}")
        if len(value) > MAX_HEADER_VALUE_LEN:
            raise TemplateValidationError(f"Header value too long for {key!r}")
        check_egress_safety(value, field_name=f"header:{key}")
        clean_headers[key] = value

    # Guarantee SEO/caching safety headers on every decoy template.
    lower_keys = {k.lower() for k in clean_headers}
    if "x-robots-tag" not in lower_keys:
        clean_headers["X-Robots-Tag"] = "noindex, nofollow"
    if "cache-control" not in lower_keys:
        clean_headers["Cache-Control"] = "no-store"

    body = raw.get("body")
    if not isinstance(body, str):
        raise TemplateValidationError("body must be a string")
    if len(body.encode("utf-8")) > MAX_TEMPLATE_BODY_BYTES:
        raise TemplateValidationError("Template body exceeds maximum allowed size")
    check_egress_safety(body, field_name="body")

    validated_at = now or datetime.now(timezone.utc)
    if validated_at.tzinfo is None:
        validated_at = validated_at.replace(tzinfo=timezone.utc)
    expires_at = validated_at + timedelta(seconds=max(60, int(ttl_seconds)))

    return ValidatedTemplate(
        id=template_id,
        surface=surface,
        route_pattern=route_pattern,
        status=status,
        headers=clean_headers,
        body=body,
        validated_at=validated_at,
        expires_at=expires_at,
    )


# ---------------------------------------------------------------------------
# Static Public Schema Metadata Extractor
# ---------------------------------------------------------------------------


def load_public_schema_metadata(schema_path: str | Path | None = None) -> dict[str, list[str]]:
    """Extract ONLY static/public table names, column names, and seed categories from schema.sql.

    Never reads live database rows, secrets, or user data.
    """
    candidates: list[Path] = []
    if schema_path is not None:
        candidates.append(Path(schema_path))
    else:
        repo_root = Path(__file__).resolve().parent.parent
        candidates.append(repo_root / "storefront" / "schema.sql")

    for path in candidates:
        if path.is_file():
            sql = path.read_text(encoding="utf-8", errors="ignore")
            tables = sorted(set(re.findall(r"(?i)CREATE\s+TABLE\s+([a-zA-Z_][a-zA-Z0-9_]*)", sql)))
            # Extract public product categories from static seed INSERT tuples: ('sku','Name','Category',...)
            categories = sorted(
                set(
                    re.findall(
                        r"\(\s*'[^']+'\s*,\s*'[^']+'\s*,\s*'([A-Za-z][A-Za-z0-9 &_-]{1,31})'\s*,",
                        sql,
                    )
                )
            )
            columns: list[str] = []
            for block in re.findall(r"(?is)CREATE\s+TABLE\s+[a-zA-Z_][a-zA-Z0-9_]*\s*\((.*?)\);", sql):
                for line in block.splitlines():
                    col_match = re.match(r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+[a-zA-Z]+", line)
                    if col_match:
                        col = col_match.group(1).lower()
                        if col not in {"primary", "foreign", "unique", "check", "constraint"}:
                            columns.append(col)
            return {
                "tables": tables or list(DEFAULT_PUBLIC_SCHEMA_METADATA["tables"]),
                "categories": categories or list(DEFAULT_PUBLIC_SCHEMA_METADATA["categories"]),
                "columns": sorted(set(columns)) or list(DEFAULT_PUBLIC_SCHEMA_METADATA["columns"]),
            }

    return {k: list(v) for k, v in DEFAULT_PUBLIC_SCHEMA_METADATA.items()}


# ---------------------------------------------------------------------------
# Zero-Tool / Zero-Egress LLM Backends
# ---------------------------------------------------------------------------


class CanaryBackend(Protocol):
    def generate_template(
        self,
        surface: str,
        metadata: Mapping[str, list[str]],
        seed: str,
    ) -> dict[str, Any]: ...

    def triage_session(self, record: TriageInput) -> dict[str, Any]: ...


class DeterministicBackend:
    """Zero-API-key, zero-network deterministic generator and triage engine (default)."""

    def generate_template(
        self,
        surface: str,
        metadata: Mapping[str, list[str]],
        seed: str,
    ) -> dict[str, Any]:
        categories = metadata.get("categories") or DEFAULT_PUBLIC_SCHEMA_METADATA["categories"]
        tables = metadata.get("tables") or DEFAULT_PUBLIC_SCHEMA_METADATA["tables"]
        digest = hashlib.sha256(f"{surface}:{seed}".encode("utf-8")).hexdigest()[:12]
        template_id = f"det-{surface}-{digest}"

        if surface == "openapi":
            body_obj = {
                "openapi": "3.1.0",
                "info": {
                    "title": "Storefront Catalog Internal Diagnostic Spec",
                    "version": "2.0.0-canary",
                },
                "paths": {
                    "/internal/v2/export": {
                        "get": {
                            "summary": f"Export catalog summary ({', '.join(categories[:4])})",
                            "parameters": [
                                {"name": "table", "in": "query", "schema": {"enum": list(tables[:4])}},
                                {"name": "cursor", "in": "query", "schema": {"type": "string"}},
                            ],
                        }
                    }
                },
            }
            return {
                "id": template_id,
                "surface": surface,
                "route_pattern": "/api/debug/openapi.json",
                "status": 200,
                "headers": {
                    "Content-Type": "application/json",
                    "X-Robots-Tag": "noindex, nofollow",
                    "Cache-Control": "no-store",
                },
                "body": json.dumps(body_obj, sort_keys=True),
            }

        if surface == "export":
            body_obj = {
                "status": "paginated",
                "dataset": tables[0] if tables else "products",
                "categories": list(categories[:4]),
                "items": [],
                "next_cursor": f"cur_{digest}",
                "note": "Synthetic diagnostic placeholder; no live records included.",
            }
            return {
                "id": template_id,
                "surface": surface,
                "route_pattern": "/internal/v2/export",
                "status": 200,
                "headers": {
                    "Content-Type": "application/json",
                    "X-Robots-Tag": "noindex, nofollow",
                    "Cache-Control": "no-store",
                },
                "body": json.dumps(body_obj, sort_keys=True),
            }

        if surface == "tarpit_html":
            items_html = "".join(
                f"<li><a href=\"/_canary/node/{digest}/{i}\">{cat} archive batch {i + 1}</a></li>"
                for i, cat in enumerate(categories[:4])
            )
            body_html = (
                "<!doctype html><html lang=\"en\"><head>"
                "<meta charset=\"utf-8\">"
                "<meta name=\"robots\" content=\"noindex, nofollow\">"
                "<title>Catalog Archive Index</title></head>"
                f"<body><h1>Archive Batch {digest}</h1><ul>{items_html}</ul></body></html>"
            )
            return {
                "id": template_id,
                "surface": surface,
                "route_pattern": "/_canary/{token}/archive",
                "status": 200,
                "headers": {
                    "Content-Type": "text/html; charset=utf-8",
                    "X-Robots-Tag": "noindex, nofollow",
                    "Cache-Control": "no-store",
                },
                "body": body_html,
            }

        # Default JSON tarpit/canary surface
        body_obj = {
            "batch": digest,
            "categories": list(categories[:4]),
            "records": [
                {"ref": f"{cat.lower()}-{digest[:6]}-{idx}", "category": cat, "status": "archived"}
                for idx, cat in enumerate(categories[:4])
            ],
            "next": f"/_canary/node/{digest}/next",
        }
        return {
            "id": template_id,
            "surface": surface if surface in ALLOWED_SURFACES else "tarpit_json",
            "route_pattern": "/_canary/{token}/page",
            "status": 200,
            "headers": {
                "Content-Type": "application/json",
                "X-Robots-Tag": "noindex, nofollow",
                "Cache-Control": "no-store",
            },
            "body": json.dumps(body_obj, sort_keys=True),
        }

    def triage_session(self, record: TriageInput) -> dict[str, Any]:
        evidence_ids = [h.id for h in record.hits]
        surfaces = sorted({h.surface for h in record.hits})
        signals = sorted({h.signal for h in record.hits})
        flags: list[str] = []
        if record.repaired_canary:
            flags.append("repaired_canary")
        if record.tarpit_depth >= 3:
            flags.append(f"deep_tarpit(depth={record.tarpit_depth})")
        if record.ua_swapped:
            flags.append("ua_swapped")

        flag_str = ", ".join(flags) if flags else "standard_canary_trip"
        summary = (
            f"Session {record.session_hash[:12]} recorded {record.hit_count} hit(s) "
            f"across surfaces={surfaces or ['none']} with signals={signals or ['none']} "
            f"(cadence={record.cadence_bucket}, flags={flag_str})."
        )
        return {
            "evidence_ids": evidence_ids,
            "summary": summary[:MAX_TRIAGE_SUMMARY_LEN],
        }


class OpenAICompatibleBackend:
    """Optional zero-tool, zero-egress OpenAI-compatible/Ollama LLM adapter.

    Enforces timeout <= 10s, max_tokens <= 512, and never passes tools/functions.
    """

    def __init__(
        self,
        url: str,
        model: str,
        api_key: str | None = None,
        *,
        timeout: float = 8.0,
        max_tokens: int = MAX_LLM_TOKENS,
        client: Any | None = None,
    ) -> None:
        if not url or not model:
            raise ValueError("CANARY_LLM_URL and CANARY_LLM_MODEL must be non-empty")
        normalized = url.rstrip("/")
        if not normalized.endswith("/chat/completions"):
            normalized = f"{normalized}/chat/completions"
        self.url = normalized
        self.model = model
        self.api_key = api_key or ""
        self.timeout = min(max(0.5, float(timeout)), MAX_LLM_TIMEOUT_SECONDS)
        self.max_tokens = min(max(32, int(max_tokens)), MAX_LLM_TOKENS)
        self._client = client

    def _chat_json(self, system_prompt: str, user_payload: dict[str, Any]) -> dict[str, Any]:
        if self._client is None and httpx is None:
            raise RuntimeError("httpx is required for OpenAICompatibleBackend")

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        # Zero tools, zero functions, hard max_tokens cap.
        request_body = {
            "model": self.model,
            "temperature": 0.2,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, sort_keys=True)},
            ],
        }

        if self._client is not None:
            resp = self._client.post(self.url, json=request_body, headers=headers, timeout=self.timeout)
        else:
            with httpx.Client(timeout=self.timeout, follow_redirects=False) as client:
                resp = client.post(self.url, json=request_body, headers=headers)

        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("LLM response content must be a string")

        cleaned = content.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("LLM JSON output must be an object")
        return parsed

    def generate_template(
        self,
        surface: str,
        metadata: Mapping[str, list[str]],
        seed: str,
    ) -> dict[str, Any]:
        system_prompt = (
            "Generate ONE synthetic HTTP decoy template as strict JSON with keys: "
            "id, surface, route_pattern, status, headers, body. "
            "Use ONLY the provided public storefront schema metadata. "
            "NEVER include private/loopback IPs, .internal/.local hostnames, secrets, "
            "<script>, event handlers, javascript: URIs, or CRLF in headers."
        )
        user_payload = {
            "surface": surface,
            "seed": seed,
            "public_metadata": {
                "tables": list(metadata.get("tables", [])),
                "categories": list(metadata.get("categories", [])),
            },
        }
        return self._chat_json(system_prompt, user_payload)

    def triage_session(self, record: TriageInput) -> dict[str, Any]:
        system_prompt = (
            "Summarize this structured canary telemetry session as strict JSON with keys: "
            "evidence_ids (array of integer hit IDs strictly from the input hits) and "
            "summary (concise factual sentence grounded only in the structured fields)."
        )
        return self._chat_json(system_prompt, record.to_allowlisted_dict())


def build_backend_from_env() -> CanaryBackend:
    """Return OpenAICompatibleBackend if CANARY_LLM_URL & CANARY_LLM_MODEL are set, else DeterministicBackend."""
    url = os.environ.get("CANARY_LLM_URL", "").strip()
    model = os.environ.get("CANARY_LLM_MODEL", "").strip()
    if url and model:
        api_key = os.environ.get("CANARY_LLM_API_KEY", "").strip() or None
        return OpenAICompatibleBackend(url=url, model=model, api_key=api_key)
    return DeterministicBackend()


# ---------------------------------------------------------------------------
# Offline Decoy Pool Generator
# ---------------------------------------------------------------------------


def generate_decoy_templates(
    db: Any | None = None,
    *,
    backend: CanaryBackend | None = None,
    fallback_backend: DeterministicBackend | None = None,
    budget: GenerationBudget | None = None,
    schema_path: str | Path | None = None,
    surfaces: Sequence[str] = DEFAULT_SURFACES,
    ttl_seconds: int = DEFAULT_TEMPLATE_TTL_SECONDS,
    now: datetime | None = None,
) -> list[ValidatedTemplate]:
    """Synthesize, validate, egress-scrub, store, and prune decoy templates offline."""
    metadata = load_public_schema_metadata(schema_path)
    primary = backend or DeterministicBackend()
    fallback = fallback_backend or DeterministicBackend()
    guard = budget or GenerationBudget()
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    seed_base = current_time.strftime("%Y%m%d%H")

    validated_templates: list[ValidatedTemplate] = []
    for surface in surfaces:
        template: ValidatedTemplate | None = None
        use_primary = not isinstance(primary, DeterministicBackend)

        if use_primary and guard.consume():
            try:
                raw = primary.generate_template(surface, metadata, seed_base)
                template = validate_template(raw, now=current_time, ttl_seconds=ttl_seconds)
                guard.record_success()
            except Exception as exc:
                guard.record_failure()
                LOG.warning(
                    "LLM template generation failed for surface=%s (%s); falling back to deterministic",
                    surface,
                    exc,
                )

        if template is None:
            raw_fallback = fallback.generate_template(surface, metadata, seed_base)
            template = validate_template(raw_fallback, now=current_time, ttl_seconds=ttl_seconds)

        validated_templates.append(template)

    if db is not None:
        for tpl in validated_templates:
            db.execute(
                """
                INSERT INTO canary_templates
                    (id, surface, route_pattern, status, headers, body, validated_at, expires_at)
                VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    surface = EXCLUDED.surface,
                    route_pattern = EXCLUDED.route_pattern,
                    status = EXCLUDED.status,
                    headers = EXCLUDED.headers,
                    body = EXCLUDED.body,
                    validated_at = EXCLUDED.validated_at,
                    expires_at = EXCLUDED.expires_at
                """,
                (
                    tpl.id,
                    tpl.surface,
                    tpl.route_pattern,
                    tpl.status,
                    json.dumps(tpl.headers, sort_keys=True),
                    tpl.body,
                    tpl.validated_at,
                    tpl.expires_at,
                ),
            )
        db.execute("DELETE FROM canary_templates WHERE expires_at <= %s", (current_time,))

    return validated_templates


# ---------------------------------------------------------------------------
# Structurally Prompt-Injection-Immune Async Triage
# ---------------------------------------------------------------------------


def is_high_confidence_escalation(record: TriageInput) -> bool:
    """Deterministic multi-signal escalation policy."""
    return (
        record.repaired_canary
        or record.tarpit_depth >= 3
        or (record.ua_swapped and record.hit_count >= 3)
    )


def verify_triage_output(raw: Mapping[str, Any], valid_evidence_ids: set[int]) -> tuple[list[int], str]:
    """Validate LLM triage output schema, egress safety, and strict evidence-ID grounding."""
    if not isinstance(raw, Mapping):
        raise ValueError("Triage output must be a JSON object")

    raw_ids = raw.get("evidence_ids")
    if not isinstance(raw_ids, list):
        raise ValueError("evidence_ids must be a list of integers")
    if valid_evidence_ids and not raw_ids:
        raise ValueError("evidence_ids must cite at least one valid hit ID")

    verified_ids: list[int] = []
    seen: set[int] = set()
    for item in raw_ids:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError("Each evidence_id must be an integer")
        if item not in valid_evidence_ids:
            raise ValueError(f"Unverified/hallucinated evidence_id: {item}")
        if item not in seen:
            seen.add(item)
            verified_ids.append(item)

    summary = raw.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary must be a non-empty string")
    summary = summary.strip()
    if len(summary) > MAX_TRIAGE_SUMMARY_LEN:
        raise ValueError("summary exceeds maximum length")
    check_egress_safety(summary, field_name="triage_summary")

    return verified_ids, summary


def triage_session_record(
    record: TriageInput,
    *,
    backend: CanaryBackend | None = None,
    fallback_backend: DeterministicBackend | None = None,
    budget: GenerationBudget | None = None,
) -> TriageResult:
    """Triage a single allowlisted TriageInput with deterministic verification & fallback."""
    primary = backend or DeterministicBackend()
    fallback = fallback_backend or DeterministicBackend()
    guard = budget or GenerationBudget()
    valid_ids = {h.id for h in record.hits}
    escalated = is_high_confidence_escalation(record)

    if not isinstance(primary, DeterministicBackend) and guard.consume():
        try:
            raw = primary.triage_session(record)
            evidence_ids, summary = verify_triage_output(raw, valid_ids)
            guard.record_success()
            source = "escalated" if escalated else "verified"
            return TriageResult(
                session_hash=record.session_hash,
                source=source,
                evidence_ids=evidence_ids,
                summary=summary,
            )
        except Exception as exc:
            guard.record_failure()
            LOG.warning(
                "LLM triage failed for session=%s (%s); using deterministic fallback",
                record.session_hash[:12],
                exc,
            )

    fb_raw = fallback.triage_session(record)
    evidence_ids, summary = verify_triage_output(fb_raw, valid_ids)
    source = "escalated" if escalated else "fallback"
    return TriageResult(
        session_hash=record.session_hash,
        source=source,
        evidence_ids=evidence_ids,
        summary=summary,
    )


def triage_sessions(
    db: Any,
    *,
    backend: CanaryBackend | None = None,
    fallback_backend: DeterministicBackend | None = None,
    budget: GenerationBudget | None = None,
    limit: int = 50,
) -> list[TriageResult]:
    """Read ONLY allowlisted columns from canary_sessions & canary_hits and write canary_triage."""
    session_rows = db.execute(
        """
        SELECT s.session_hash, s.hit_count, s.tarpit_depth,
               s.ua_swapped, s.repaired_canary, s.cadence_bucket
        FROM canary_sessions s
        WHERE s.hit_count > 0
          AND NOT EXISTS (
              SELECT 1 FROM canary_triage t
              WHERE t.session_hash = s.session_hash
                AND t.created_at >= s.last_seen
          )
        ORDER BY s.last_seen DESC
        LIMIT %s
        """,
        (max(1, int(limit)),),
    ).fetchall()

    results: list[TriageResult] = []
    for row in session_rows:
        session_dict = {
            "session_hash": row[0],
            "hit_count": row[1],
            "tarpit_depth": row[2],
            "ua_swapped": row[3],
            "repaired_canary": row[4],
            "cadence_bucket": row[5] or "unknown",
        }
        hit_rows = db.execute(
            """
            SELECT id, surface, signal
            FROM canary_hits
            WHERE session_hash = %s
            ORDER BY id DESC
            LIMIT 50
            """,
            (session_dict["session_hash"],),
        ).fetchall()
        hits_list = [{"id": h[0], "surface": h[1], "signal": h[2]} for h in hit_rows]

        triage_input = TriageInput.from_records(session_dict, hits_list)
        result = triage_session_record(
            triage_input,
            backend=backend,
            fallback_backend=fallback_backend,
            budget=budget,
        )
        db.execute(
            """
            INSERT INTO canary_triage (session_hash, source, evidence_ids, summary)
            VALUES (%s, %s, %s::jsonb, %s)
            """,
            (
                result.session_hash,
                result.source,
                json.dumps(result.evidence_ids),
                result.summary,
            ),
        )
        results.append(result)

    return results


# ---------------------------------------------------------------------------
# DB Connection & CLI Loop
# ---------------------------------------------------------------------------


def connect():
    """Open a PostgreSQL connection using standard libpq environment variables."""
    if psycopg is None:
        raise RuntimeError("psycopg is required for database operations")
    return psycopg.connect(connect_timeout=2, options="-c statement_timeout=2000")


def run_once(
    *,
    backend: CanaryBackend | None = None,
    budget: GenerationBudget | None = None,
    schema_path: str | Path | None = None,
    ttl_seconds: int = DEFAULT_TEMPLATE_TTL_SECONDS,
) -> dict[str, int]:
    """Execute a single offline generation + triage cycle against PostgreSQL."""
    active_backend = backend or build_backend_from_env()
    active_budget = budget or GenerationBudget(
        max_per_hour=int(os.environ.get("CANARY_MAX_PER_HOUR", str(DEFAULT_MAX_PER_HOUR))),
        max_per_day=int(os.environ.get("CANARY_MAX_PER_DAY", str(DEFAULT_MAX_PER_DAY))),
    )
    with connect() as db:
        templates = generate_decoy_templates(
            db,
            backend=active_backend,
            budget=active_budget,
            schema_path=schema_path,
            ttl_seconds=ttl_seconds,
        )
        triaged = triage_sessions(db, backend=active_backend, budget=active_budget)
    return {"templates": len(templates), "triaged": len(triaged)}


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MyAutoWAF Phase 3 offline adaptive canary pool & async triage worker."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single template generation + triage cycle and exit.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.environ.get("CANARY_WORKER_INTERVAL", str(DEFAULT_WORKER_INTERVAL))),
        help="Loop interval in seconds (default: CANARY_WORKER_INTERVAL or 60).",
    )
    parser.add_argument(
        "--schema-path",
        default=os.environ.get("CANARY_SCHEMA_PATH", ""),
        help="Optional path to storefront/schema.sql for static public metadata.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=os.environ.get("CANARY_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    schema_path = args.schema_path or None
    ttl_seconds = int(os.environ.get("CANARY_TEMPLATE_TTL", str(DEFAULT_TEMPLATE_TTL_SECONDS)))
    backend = build_backend_from_env()
    budget = GenerationBudget(
        max_per_hour=int(os.environ.get("CANARY_MAX_PER_HOUR", str(DEFAULT_MAX_PER_HOUR))),
        max_per_day=int(os.environ.get("CANARY_MAX_PER_DAY", str(DEFAULT_MAX_PER_DAY))),
    )

    if args.once:
        stats = run_once(
            backend=backend,
            budget=budget,
            schema_path=schema_path,
            ttl_seconds=ttl_seconds,
        )
        LOG.info("Completed single cycle: %s", stats)
        return 0

    stop = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    interval = max(1.0, float(args.interval))
    LOG.info("Starting canary_worker loop (interval=%.1fs, backend=%s)", interval, type(backend).__name__)
    while not stop:
        try:
            stats = run_once(
                backend=backend,
                budget=budget,
                schema_path=schema_path,
                ttl_seconds=ttl_seconds,
            )
            LOG.info("Cycle complete: %s", stats)
        except Exception as exc:
            LOG.error("Worker cycle failed (fail-open, will retry): %s", exc)
        deadline = time.monotonic() + interval
        while not stop and time.monotonic() < deadline:
            time.sleep(min(0.5, deadline - time.monotonic()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
