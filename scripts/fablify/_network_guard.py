"""Connection guard shared by the test suite and launcher."""

from importlib import import_module


class NetworkBlockedError(RuntimeError):
    """Raised when a test attempts to open a network connection."""


def block_connection(*args, **kwargs):
    raise NetworkBlockedError("Network connections are disabled during tests")


def install():
    """Disable the connection entry points used by the test suite."""
    socket = import_module("socket")
    socket.socket.connect = block_connection
    socket.create_connection = block_connection
