import socket


class NetworkBlockedError(RuntimeError):
    """Raised when a test attempts to open a network connection."""


def block_connection(*args, **kwargs):
    raise NetworkBlockedError("Network connections are disabled during tests")


socket.socket.connect = block_connection
socket.create_connection = block_connection
