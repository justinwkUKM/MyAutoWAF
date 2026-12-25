"""Stage 1: Allowlist telemetry sanitization and idempotent JSONL ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

REQUIRED_FIELDS = ("zone", "event_id", "status")
ALLOWED_FIELDS = {
    "zone",
    "event_id",
    "ts",
    "method",
    "route",
    "status",
    "duration_ms",
    "client_id",
    "asn",
    "ja4",
    "browser_family",
    "verified_bot",
}


@dataclass(frozen=True)
class ImportReceipt:
    inserted: int
    duplicate: int
    invalid: int

    @property
    def total(self) -> int:
        return self.inserted + self.duplicate + self.invalid


class InMemoryEventStore:
    """Idempotent event store keyed by (zone, event_id)."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, int], dict[str, Any]] = {}

    def import_rows(self, rows: Iterable[dict[str, Any]]) -> ImportReceipt:
        inserted = 0
        duplicate = 0
        invalid = 0

        for raw in rows:
            if not isinstance(raw, dict):
                invalid += 1
                continue
            zone = raw.get("zone")
            event_id = raw.get("event_id")
            status = raw.get("status")
            if (
                not isinstance(zone, str)
                or not zone.strip()
                or type(event_id) is not int
                or type(status) is not int
                or not (100 <= status <= 599)
            ):
                invalid += 1
                continue

            key = (zone, event_id)
            if key in self._rows:
                duplicate += 1
                continue

            # Build telemetry strictly from the allowlist so sensitive fields are never stored.
            sanitized = {k: v for k, v in raw.items() if k in ALLOWED_FIELDS}
            self._rows[key] = sanitized
            inserted += 1

        return ImportReceipt(inserted=inserted, duplicate=duplicate, invalid=invalid)

    def all_events(self) -> list[dict[str, Any]]:
        return [self._rows[k] for k in sorted(self._rows)]
