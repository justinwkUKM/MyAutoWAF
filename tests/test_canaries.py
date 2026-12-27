"""Unit tests for Phase 1 deterministic canaries and Phase 2 stateful tarpit."""

from __future__ import annotations

import gzip
import json
import pytest

from deployment import canaries, tarpit


# ---------------------------------------------------------------------------
# Phase 1: HMAC token minting & verification
# ---------------------------------------------------------------------------


def test_hmac_mint_and_verify_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token(nonce="abc12345")
    assert token.startswith("abc12345.")
    assert token == canaries.mint_token(nonce="abc12345")

    session_hash = canaries.verify_token(token)
    assert session_hash is not None
    assert len(session_hash) == 32
    assert all(ch in "0123456789abcdef" for ch in session_hash)
    assert canaries.verify_token(token) == session_hash


def test_hmac_ephemeral_fallback_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WAF_CANARY_SECRET", raising=False)
    t1 = canaries.mint_token()
    t2 = canaries.mint_token()
    assert t1 != t2
    assert canaries.verify_token(t1) is not None
    assert canaries.verify_token(t2) is not None


@pytest.mark.parametrize(
    "forged",
    [
        "",
        "not-a-token",
        "abc12345.000000000000000000000000",
        "abc12345.deadbeef",
        ".000000000000000000000000",
        "a/b.000000000000000000000000",
        "abc12345.ZZZZZZZZZZZZZZZZZZZZZZZZ",
    ],
)
def test_forged_and_malformed_tokens_rejected(
    monkeypatch: pytest.MonkeyPatch, forged: str
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    assert canaries.verify_token(forged) is None


def test_token_rejected_under_different_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "secret-A")
    token = canaries.mint_token("nonce42")
    assert canaries.verify_token(token) is not None

    monkeypatch.setenv("WAF_CANARY_SECRET", "secret-B")
    assert canaries.verify_token(token) is None


# ---------------------------------------------------------------------------
# Phase 1: Dispenser vs. Sentinel separation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/robots.txt", "robots.txt", "/llms.txt", "/.well-known/llms.txt"])
def test_render_dispenser_returns_200_and_never_trips_sentinel(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("disp01")

    rendered = canaries.render_dispenser(path, token)
    assert rendered is not None
    status, headers, body = rendered
    assert status == 200
    assert "text/plain" in headers["Content-Type"]
    text = body.decode("utf-8")
    if "robots.txt" in path:
        assert "Disallow: /_canary/" in text
        assert "Disallow: /internal/v2/export" in text
    else:
        assert f"/_canary/{token}" in text
        assert "/internal/v2/export" in text
        assert "yranac_amrof_" in text

    # Dispensers must NEVER count as canary hits.
    assert canaries.is_dispenser_path(path) is True
    assert canaries.inspect_request(path, {"User-Agent": "Googlebot/2.1"}) is None
    assert canaries.inspect_request(path, {"X-Debug-Hint": f"diag-ref={token}"}) is None


def test_render_dispenser_returns_none_for_non_dispensers() -> None:
    assert canaries.render_dispenser("/", "tok.123") is None
    assert canaries.render_dispenser("/_canary/tok.123", "tok.123") is None
    assert canaries.render_dispenser("/internal/v2/export", "tok.123") is None


def test_inspect_canary_token_path_verified_and_forged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("sess01")
    expected_hash = canaries.verify_token(token)

    hit = canaries.inspect_request(f"/_canary/{token}", {})
    assert hit is not None
    assert hit.surface == "canary_token_path"
    assert hit.signal == "canary_path"
    assert hit.verified is True
    assert hit.session_hash == expected_hash
    assert hit.tarpit_depth == 0

    deep_hit = canaries.inspect_request(f"_canary/{token}/page/4", {})
    assert deep_hit is not None
    assert deep_hit.verified is True
    assert deep_hit.tarpit_depth == 4

    forged_hit = canaries.inspect_request("/_canary/forged.000000000000000000000000", {})
    assert forged_hit is not None
    assert forged_hit.surface == "canary_token_path"
    assert forged_hit.verified is False
    assert forged_hit.session_hash is None


@pytest.mark.parametrize(
    ("path", "expected_signal"),
    [
        ("/internal/v2/export", "internal_export"),
        ("internal/v2/export", "internal_export"),
        ("/api/debug/openapi.json", "debug_openapi"),
    ],
)
def test_inspect_static_sentinels(path: str, expected_signal: str) -> None:
    hit = canaries.inspect_request(path, {})
    assert hit is not None
    assert hit.surface == "sentinel_path"
    assert hit.signal == expected_signal
    assert hit.verified is False


def test_inspect_replayed_decoy_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("hdr01")
    expected_hash = canaries.verify_token(token)

    hit = canaries.inspect_request("/products", {"X-Debug-Hint": f"diag-ref={token}"})
    assert hit is not None
    assert hit.surface == "decoy_header"
    assert hit.signal == "x_debug_hint"
    assert hit.verified is True
    assert hit.session_hash == expected_hash

    hit2 = canaries.inspect_request("/products", {"x-canary-token": "forged-value"})
    assert hit2 is not None
    assert hit2.surface == "decoy_header"
    assert hit2.signal == "x_canary_token"
    assert hit2.verified is False
    assert hit2.session_hash is None


# ---------------------------------------------------------------------------
# Phase 1: Corrupted vs. Repaired honeytoken detection
# ---------------------------------------------------------------------------


def test_corrupted_and_repaired_honeytoken_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("honey01")
    expected_hash = canaries.verify_token(token)

    corrupted = canaries.make_corrupted_honeytoken(token)
    assert corrupted.startswith("yranac_amrof_")

    # Raw corrupted key echoed by regex scraper
    raw_hit = canaries.inspect_request("/search", {"X-Api-Key": corrupted})
    assert raw_hit is not None
    assert raw_hit.surface == "honeytoken"
    assert raw_hit.signal == "corrupted_honeytoken"
    assert raw_hit.repaired_canary is False
    assert raw_hit.verified is True
    assert raw_hit.session_hash == expected_hash

    # Repaired key fixed by reasoning LLM (prefix un-reversed -> forma_canary_)
    repaired = f"forma_canary_{token}"
    rep_hit = canaries.inspect_request(
        "/search",
        {"Authorization": f"Bearer {repaired}"},
    )
    assert rep_hit is not None
    assert rep_hit.surface == "honeytoken"
    assert rep_hit.signal == "repaired_honeytoken"
    assert rep_hit.repaired_canary is True
    assert rep_hit.verified is True
    assert rep_hit.session_hash == expected_hash

    # Repaired key in query params with unverified suffix still triggers repaired_canary=True
    q_hit = canaries.inspect_request(
        "/search",
        {},
        query_params={"api_key": "forma_canary_deadbeef9999"},
    )
    assert q_hit is not None
    assert q_hit.surface == "honeytoken"
    assert q_hit.repaired_canary is True
    assert q_hit.verified is False


def test_normal_request_returns_no_canary_hit() -> None:
    assert canaries.inspect_request("/demo/available", {"User-Agent": "Mozilla/5.0"}, {"page": "1"}) is None


# ---------------------------------------------------------------------------
# Phase 1: Safe passive response injector
# ---------------------------------------------------------------------------


def test_inject_html_2xx_adds_passive_comment_and_strips_content_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("html01")
    orig = b"<html><body><h1>Shop</h1></body></html>"
    headers = {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Length": str(len(orig)),
    }

    new_body, new_headers, mutated = canaries.inject_response_lure(orig, 200, headers, token)
    assert mutated is True
    assert "Content-Length" not in new_headers
    assert "content-length" not in {k.lower() for k in new_headers}
    assert f"diag-ref={token}" in new_headers["X-Debug-Hint"]
    assert f'</_canary/{token}>; rel="describedby"' in new_headers["Link"]

    decoded = new_body.decode("utf-8")
    assert "<!-- diagnostic-canary:" in decoded
    assert f"/_canary/{token}" in decoded
    assert "yranac_amrof_" in decoded
    assert "<script" not in decoded.lower()
    assert "<a " not in decoded.lower()
    assert decoded.endswith("</body></html>")


def test_inject_json_4xx_adds_hint_and_strips_content_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("json01")
    orig = json.dumps({"error": "not_found"}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Content-Length": str(len(orig)),
        "Link": '</docs>; rel="help"',
    }

    new_body, new_headers, mutated = canaries.inject_response_lure(orig, 404, headers, token)
    assert mutated is True
    assert "Content-Length" not in new_headers
    assert '</docs>; rel="help"' in new_headers["Link"]
    assert f'</_canary/{token}>; rel="describedby"' in new_headers["Link"]

    parsed = json.loads(new_body.decode("utf-8"))
    assert parsed["error"] == "not_found"
    assert parsed["_hint"]["describedby"] == f"/_canary/{token}"
    assert parsed["_hint"]["diagnostic_key_reversed_prefix"].startswith("yranac_amrof_")


def test_inject_skips_body_mutation_on_compressed_and_non_utf8(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("safe01")

    gz_body = gzip.compress(b"<html><body>Hello</body></html>")
    gz_headers = {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Encoding": "gzip",
        "Content-Length": str(len(gz_body)),
    }
    out_body, out_headers, mutated = canaries.inject_response_lure(gz_body, 200, gz_headers, token)
    assert mutated is False
    assert out_body == gz_body
    assert out_headers["Content-Length"] == str(len(gz_body))
    assert "X-Debug-Hint" in out_headers
    assert "Link" in out_headers

    bad_utf8 = b"\xff\xfe<html><body>binary</body></html>"
    bad_headers = {
        "Content-Type": "text/html",
        "Content-Length": str(len(bad_utf8)),
    }
    out_body2, out_headers2, mutated2 = canaries.inject_response_lure(bad_utf8, 200, bad_headers, token)
    assert mutated2 is False
    assert out_body2 == bad_utf8
    assert out_headers2["Content-Length"] == str(len(bad_utf8))


def test_inject_skips_json_200_and_non_object_json_4xx(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("json02")

    ok_body = b'{"ok":true}'
    b1, h1, m1 = canaries.inject_response_lure(
        ok_body, 200, {"Content-Type": "application/json", "Content-Length": str(len(ok_body))}, token
    )
    assert m1 is False
    assert b1 == ok_body
    assert "Content-Length" in h1

    arr_body = b'["err1","err2"]'
    b2, _, m2 = canaries.inject_response_lure(
        arr_body, 400, {"Content-Type": "application/json"}, token
    )
    assert m2 is False
    assert b2 == arr_body


def test_inject_skips_206_partial_204_304_head_and_content_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("range01")

    # 3-byte HTTP 206 Partial Content with Content-Range + ETag must remain intact
    partial_body = b"<b>"
    partial_headers = {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Length": "3",
        "Content-Range": "bytes 0-2/100",
        "ETag": '"partial-etag-1"',
    }
    out_body, out_headers, mutated = canaries.inject_response_lure(
        partial_body, 206, partial_headers, token
    )
    assert mutated is False
    assert out_body == b"<b>"
    assert len(out_body) == 3
    assert out_headers["Content-Range"] == "bytes 0-2/100"
    assert out_headers["ETag"] == '"partial-etag-1"'
    assert out_headers["Content-Length"] == "3"

    # 204 No Content, 304 Not Modified, HEAD, and 200 with Content-Range must not mutate body
    for status, method, hdrs, body in [
        (204, "GET", {"Content-Type": "text/html", "ETag": '"e204"'}, b""),
        (304, "GET", {"Content-Type": "text/html", "ETag": '"e304"'}, b""),
        (200, "HEAD", {"Content-Type": "text/html", "Content-Length": "42", "ETag": '"ehead"'}, b""),
        (200, "GET", {"Content-Type": "text/html", "Content-Range": "bytes 0-2/10", "ETag": '"erange"'}, b"<b>"),
    ]:
        b_out, h_out, m_out = canaries.inject_response_lure(body, status, hdrs, token, method=method)
        assert m_out is False
        assert b_out == body
        assert h_out["ETag"] == hdrs["ETag"]


def test_inject_strips_stale_representation_metadata_on_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WAF_CANARY_SECRET", "test-secret-key-01")
    token = canaries.mint_token("meta01")

    orig = b"<html><body><h1>Catalog</h1></body></html>"
    headers = {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Length": str(len(orig)),
        "ETag": '"v1-html"',
        "Content-MD5": "1B2M2Y8AsgTpgAmY7PhCfg==",
        "Digest": "sha-256=abcdef==",
        "Repr-Digest": "sha-256=:abcdef=:",
        "Cache-Control": "no-store",
    }
    new_body, new_headers, mutated = canaries.inject_response_lure(orig, 200, headers, token)
    assert mutated is True
    assert b"<!-- diagnostic-canary:" in new_body
    lower_keys = {k.lower() for k in new_headers}
    for stale in ("content-length", "etag", "content-md5", "digest", "repr-digest", "content-range"):
        assert stale not in lower_keys
    assert new_headers["Cache-Control"] == "no-store"

    # Also verify JSON 4xx strips stale representation metadata case-insensitively
    json_orig = b'{"error":"not_found"}'
    json_headers = {
        "Content-Type": "application/json",
        "content-length": str(len(json_orig)),
        "etag": '"v1-json"',
        "repr-digest": "sha-256=:1234=:",
    }
    j_body, j_headers, j_mutated = canaries.inject_response_lure(json_orig, 404, json_headers, token)
    assert j_mutated is True
    assert "_hint" in json.loads(j_body.decode("utf-8"))
    j_lower = {k.lower() for k in j_headers}
    assert "content-length" not in j_lower
    assert "etag" not in j_lower
    assert "repr-digest" not in j_lower


# ---------------------------------------------------------------------------
# Phase 2: Deterministic stateful tarpit
# ---------------------------------------------------------------------------


def test_tarpit_deterministic_html_and_json_bounded() -> None:
    sess = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    token = "abc12345.0123456789abcdef01234567"

    s1, h1, b1 = tarpit.build_tarpit_response(sess, f"/_canary/{token}", depth=0, max_depth=8)
    s2, h2, b2 = tarpit.build_tarpit_response(sess, f"/_canary/{token}", depth=0, max_depth=8)
    assert (s1, h1, b1) == (s2, h2, b2)
    assert s1 == 200
    assert h1["X-Robots-Tag"] == "noindex, nofollow"
    assert h1["Cache-Control"] == "no-store"
    assert "text/html" in h1["Content-Type"]
    assert len(b1) < tarpit.MAX_TARPIT_BYTES
    assert f"/_canary/{token}/page/1" in b1.decode("utf-8")
    assert "<script" not in b1.decode("utf-8").lower()

    # JSON sentinel path produces deterministic paginated JSON
    sj, hj, bj = tarpit.build_tarpit_response(sess, "/internal/v2/export", depth=2, max_depth=8)
    assert sj == 200
    assert hj["X-Robots-Tag"] == "noindex, nofollow"
    assert hj["Cache-Control"] == "no-store"
    assert "application/json" in hj["Content-Type"]
    assert len(bj) < tarpit.MAX_TARPIT_BYTES
    payload = json.loads(bj.decode("utf-8"))
    assert payload["page"] == 2
    assert payload["next_page"].endswith("/page/3")
    assert len(payload["items"]) >= 3


def test_tarpit_depth_cap_fails_closed_to_429() -> None:
    sess = "0123456789abcdef0123456789abcdef"
    status, headers, body = tarpit.build_tarpit_response(
        sess, "/_canary/tok.123/page/8", depth=8, max_depth=8
    )
    assert status == 429
    assert headers["X-Robots-Tag"] == "noindex, nofollow"
    assert headers["Cache-Control"] == "no-store"
    assert headers["Retry-After"] == "60"
    assert len(body) < tarpit.MAX_TARPIT_BYTES
    assert json.loads(body.decode("utf-8"))["error"] == "rate_limit_exceeded"


def test_tarpit_template_override_enforces_safety_headers_and_size() -> None:
    sess = "0123456789abcdef0123456789abcdef"
    override = {
        "status": 200,
        "headers": {
            "Content-Type": "application/json",
            "X-Robots-Tag": "index, follow",  # must be overridden
            "X-Evil\r\nInjected": "bad",       # must be dropped
        },
        "body": "x" * 10000,                   # must be bounded < 4 KB
    }
    status, headers, body = tarpit.build_tarpit_response(
        sess, "/api/debug/openapi.json", depth=1, max_depth=8, template_override=override
    )
    assert status == 200
    assert headers["X-Robots-Tag"] == "noindex, nofollow"
    assert headers["Cache-Control"] == "no-store"
    assert all("\r" not in k and "\n" not in k for k in headers)
    assert len(body) < tarpit.MAX_TARPIT_BYTES

    # Depth cap still takes precedence over template_override
    capped_status, _, _ = tarpit.build_tarpit_response(
        sess, "/api/debug/openapi.json", depth=8, max_depth=8, template_override=override
    )
    assert capped_status == 429


def test_tarpit_delay_seconds_deterministic_and_bounded() -> None:
    sess = "fedcba9876543210fedcba9876543210"
    for depth in range(10):
        d1 = tarpit.tarpit_delay_seconds(sess, depth)
        d2 = tarpit.tarpit_delay_seconds(sess, depth)
        assert d1 == d2
        assert 0.08 <= d1 <= 0.25
