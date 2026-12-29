from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import pytest

DEPLOYMENT = str(Path(__file__).resolve().parents[1] / "deployment")
if DEPLOYMENT not in sys.path:
    sys.path.insert(0, DEPLOYMENT)

import ip_intelligence as intel


def test_valid_feed_deduplicates_and_applies_allowlist():
    result = intel.parse_ip_feed(
        "8.8.8.8\n1.1.1.1\n8.8.8.8\n",
        allowlist=["1.1.1.1"],
    )
    assert result == {intel.ipaddress.ip_address("8.8.8.8")}


@pytest.mark.parametrize(
    "body",
    [
        "",
        "# generated list\n8.8.8.8",
        "8.8.8.0/24",
        "127.0.0.1",
        "not-an-ip",
    ],
)
def test_rejects_empty_comments_cidrs_private_and_invalid_values(body):
    with pytest.raises(ValueError):
        intel.parse_ip_feed(body)


def test_feed_size_is_bounded():
    with pytest.raises(ValueError, match="entry limit"):
        intel.parse_ip_feed("8.8.8.8\n1.1.1.1", max_entries=1)


def test_matching_is_family_aware_and_handles_invalid_peer():
    snapshot = intel.FeedSnapshot(
        blocked=frozenset({intel.ipaddress.ip_address("8.8.8.8")})
    )
    assert intel.is_listed("8.8.8.8", snapshot)
    assert not intel.is_listed("8.8.4.4", snapshot)
    assert not intel.is_listed("invalid", snapshot)


def test_allowlist_validation():
    assert intel.parse_allowlist("8.8.8.8, 1.1.1.1") == ("8.8.8.8", "1.1.1.1")
    with pytest.raises(ValueError):
        intel.parse_allowlist("not-an-ip")
