"""Localhost-only policy for development services."""

import ipaddress


def require_loopback(host: str) -> str:
    """Return ``host`` if it is a loopback address, otherwise raise ``ValueError``.

    Names other than ``localhost`` are rejected without a DNS lookup, because
    what they resolve to can change after the check.
    """
    if host == "localhost":
        return host
    try:
        if ipaddress.ip_address(host).is_loopback:
            return host
    except ValueError:
        pass
    raise ValueError(f"Host {host!r} is not a loopback address; development services must stay on localhost")
