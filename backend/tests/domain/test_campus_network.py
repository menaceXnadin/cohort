"""Campus network list (docs/system/face-verification.md §9a): parsing, matching, suggestions."""
from __future__ import annotations

import pytest

from app.services.campus_network import (
    MAX_NETWORKS,
    describe_address,
    is_on_campus,
    parse_networks,
)


@pytest.mark.parametrize("address,networks,expected", [
    ("203.0.113.7", ["203.0.113.7"], True),
    ("203.0.113.8", ["203.0.113.7"], False),
    ("203.0.113.200", ["198.51.100.0/24", "203.0.113.0/24"], True),
    ("203.0.114.1", ["203.0.113.0/24"], False),
    ("::ffff:203.0.113.7", ["203.0.113.0/24"], True),  # IPv4 written as IPv6
    ("2001:db8:1:2::9", ["2001:db8:1::/48"], True),
    ("2001:db8:2::9", ["2001:db8:1::/48"], False),
    ("2001:db8:1::9", ["203.0.113.0/24"], False),
    ("203.0.113.7", [], False),
    (None, ["203.0.113.0/24"], False),
    ("unknown", ["203.0.113.0/24"], False),
])
def test_is_on_campus(address, networks, expected):
    assert is_on_campus(address, networks) is expected


def test_entries_are_put_in_standard_form_without_repeats():
    entries, errors = parse_networks([" 203.0.113.9/24 ", "203.0.113.0/24", "198.51.100.4/32", "2001:DB8::1/48"])
    assert errors == []
    assert entries == ("203.0.113.0/24", "198.51.100.4", "2001:db8::/48")


@pytest.mark.parametrize("value", ["0.0.0.0/0", "::/0", "10.0.0.0/7", "campus", "203.0.113.300", "", None, 5])
def test_bad_entries_are_reported(value):
    entries, errors = parse_networks([value, "203.0.113.7"])
    assert entries == ("203.0.113.7",) and len(errors) == 1


def test_list_limits():
    assert parse_networks("203.0.113.7")[1] and parse_networks(None)[1]
    assert parse_networks(["203.0.113.7"] * (MAX_NETWORKS + 1))[1]


def test_suggestion_for_the_current_address():
    assert describe_address("203.0.113.7") == {
        "address": "203.0.113.7", "suggested_network": "203.0.113.7", "is_private": True}  # documentation range
    assert describe_address("8.8.8.8")["is_private"] is False
    assert describe_address("2400:1a00:b1e0:5::77")["suggested_network"] == "2400:1a00:b1e0:5::/64"
    assert describe_address("127.0.0.1")["is_private"] is True
    assert describe_address(None) == {"address": None, "suggested_network": None, "is_private": False}
