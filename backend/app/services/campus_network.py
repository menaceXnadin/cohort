"""Campus network list (docs/system/face-verification.md §9a): which internet addresses count
as "on campus" for face check-in.

Pure helpers over plain strings: parse what an admin typed, test a visitor's address, and
suggest an entry for the address an admin is using now. No database access.
"""
from __future__ import annotations

import ipaddress
from typing import Any, Iterable, Optional, Union

MAX_NETWORKS = 50
#: Wider entries are refused: they would let in a large part of the internet.
MIN_PREFIX = {4: 8, 6: 16}
#: An IPv6 network gives every device its own address, so a suggestion covers the whole subnet.
IPV6_SUGGESTED_PREFIX = 64

IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]


def parse_address(value: Optional[str]) -> Optional[IPAddress]:
    """The visitor's address, or ``None`` if unreadable. IPv4 written as IPv6 becomes IPv4."""
    try:
        address = ipaddress.ip_address((value or "").strip().split("%", 1)[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def _label(network) -> str:
    """``203.0.113.7`` for a single address, ``203.0.113.0/24`` for a range."""
    return str(network.network_address) if network.num_addresses == 1 else str(network)


def normalize_network(value: Any) -> str:
    """One entry in its standard form. Raises ``ValueError`` with a message for the admin."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Each campus network must be an address such as 203.0.113.7 or a range such as 203.0.113.0/24")
    text = value.strip()
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise ValueError(f"'{text[:60]}' is not an internet address or range (use 203.0.113.7 or 203.0.113.0/24)") from None
    if network.prefixlen < MIN_PREFIX[network.version]:
        raise ValueError(f"'{text[:60]}' covers too many addresses (use /{MIN_PREFIX[network.version]} or narrower)")
    return _label(network)


def parse_networks(values: Any) -> tuple[tuple[str, ...], list[str]]:
    """``(entries in standard form without repeats, problems)``."""
    if not isinstance(values, (list, tuple)):
        return (), ["'campus_networks' must be a list of addresses"]
    if len(values) > MAX_NETWORKS:
        return (), [f"'campus_networks' can have at most {MAX_NETWORKS} entries"]
    entries: dict[str, None] = {}
    errors: list[str] = []
    for value in values:
        try:
            entries[normalize_network(value)] = None
        except ValueError as err:
            errors.append(str(err))
    return tuple(entries), errors


def is_on_campus(address: Optional[str], networks: Iterable[str]) -> bool:
    """Whether ``address`` is inside one of ``networks`` (an unreadable address never is)."""
    visitor = parse_address(address)
    return visitor is not None and any(visitor in ipaddress.ip_network(n) for n in networks)


def describe_address(address: Optional[str]) -> dict[str, Any]:
    """What an admin needs to add the network they are using now."""
    visitor = parse_address(address)
    if visitor is None:
        return {"address": None, "suggested_network": None, "is_private": False}
    prefix = IPV6_SUGGESTED_PREFIX if visitor.version == 6 and not visitor.is_loopback else visitor.max_prefixlen
    return {
        "address": str(visitor),
        "suggested_network": _label(ipaddress.ip_network(f"{visitor}/{prefix}", strict=False)),
        "is_private": visitor.is_private,
    }
