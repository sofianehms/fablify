"""Dispatch a launcher invocation to a Fablify module."""

import os
import sys


if os.environ.get("FABLIFY_NO_NETWORK") == "1":
    from fablify._network_guard import install

    install()

import importlib
import re

from fablify.hookio import fail_open


def main(argv):
    """Validate the module name and pass the remaining arguments to it."""
    name = argv[0] if argv and re.fullmatch(r"[a-z_]+", argv[0]) else None
    try:
        if name is None:
            raise ValueError("Invalid module name")
        return importlib.import_module(f"fablify.{name}").main(argv[1:]) or 0
    except Exception as error:
        fail_open(name or "launcher", error, {})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
