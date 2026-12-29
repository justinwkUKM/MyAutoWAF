"""Small, fail-safe consumer for newline-delimited IP threat feeds."""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable


@dataclass
class FeedSnapshot:
    blocked: frozenset[ipaddress.IPv4Address | ipaddress.IPv6Address] = frozenset()
    etag: str | None = None
    fetched_at: datetime | None = None
    last_error: str | None = None


def parse_ip_feed(
    body: str,
    *,
    allowlist: Iterable[str] = (),
    max_entries: int = 50_000,
) -> frozenset[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Validate a bare-IP EDL. Reject CIDRs, comments, private and special-use IPs."""
    allowed = {ipaddress.ip_address(value.strip()) for value in allowlist if value.strip()}
    entries: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
    for number, raw in enumerate(body.splitlines(), 1):
        value = raw.strip()
        if not value:
            continue
        if value.startswith("#"):
            raise ValueError(f"unexpected comment on line {number}")
        try:
            address = ipaddress.ip_address(value)
        except ValueError as exc:
            raise ValueError(f"invalid bare IP on line {number}") from exc
        if not address.is_global:
            raise ValueError(f"non-public IP on line {number}")
        if address not in allowed:
            entries.add(address)
        if len(entries) > max_entries:
            raise ValueError("feed exceeds configured entry limit")
    if not entries:
        raise ValueError("refusing an empty IP feed")
    return frozenset(entries)


def is_listed(client_ip: str, snapshot: FeedSnapshot) -> bool:
    try:
        return ipaddress.ip_address(client_ip) in snapshot.blocked
    except ValueError:
        return False


def parse_allowlist(raw: str) -> tuple[str, ...]:
    """Validate manually maintained single-IP exceptions."""
    result = []
    for value in raw.split(","):
        value = value.strip()
        if value:
            result.append(str(ipaddress.ip_address(value)))
    return tuple(result)


def fresh_at(snapshot: FeedSnapshot) -> datetime:
    return snapshot.fetched_at or datetime.min.replace(tzinfo=timezone.utc)
