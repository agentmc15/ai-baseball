"""Offline test defaults for the platform.

Tests may use ``tmp_path`` for all mutable storage.  Network access is denied at the
socket boundary so a future test must explicitly opt into a fake/injected transport.
"""

import socket
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def deny_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network access is denied in tests")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket.socket, "sendto", blocked)


@pytest.fixture
def platform_root(tmp_path: Path) -> Path:
    """An isolated writable root for platform storage tests."""
    root = tmp_path / "mlb-platform"
    root.mkdir()
    return root
