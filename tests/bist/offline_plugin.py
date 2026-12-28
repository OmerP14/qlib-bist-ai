"""Pytest plugin that fails any connection or lookup beyond localhost.

tests/bist loads it automatically. For upstream tests:
    python -m pytest -p offline_plugin ...   (with PYTHONPATH=tests/bist)
"""

import socket

import pytest

from qlib_bist.security import require_loopback

_connect, _connect_ex, _getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


class NetworkBlockedError(RuntimeError):
    pass


def _check(host):
    try:
        require_loopback(host.decode() if isinstance(host, bytes) else host)
    except ValueError as error:
        raise NetworkBlockedError(f"Network access is blocked in tests: {host!r}") from error


def _guard(original):
    def guarded(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            _check(address[0])
        return original(self, address)

    return guarded


def _guarded_getaddrinfo(host, *args, **kwargs):
    if host:
        _check(host)
    return _getaddrinfo(host, *args, **kwargs)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    socket.socket.connect = _guard(_connect)
    socket.socket.connect_ex = _guard(_connect_ex)
    socket.getaddrinfo = _guarded_getaddrinfo


def pytest_unconfigure(config):
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    socket.getaddrinfo = _getaddrinfo
