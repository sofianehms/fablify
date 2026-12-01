"""Run hooks in memory or through the real launcher."""

from contextlib import redirect_stdout
from importlib import import_module
import io
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]


def run_in_process(module, event):
    """Return captured stdout and elapsed seconds for the module entry point."""
    if isinstance(module, str):
        module = import_module(f"scripts.fablify.{module}")
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode("utf-8")))
    stdout = io.StringIO()
    with stdin, patch("sys.stdin", stdin), redirect_stdout(stdout):
        start = time.monotonic()
        module.main([])
        duration = time.monotonic() - start
    return stdout.getvalue(), duration


def run_launcher(module, event, *, root=ROOT, env=None, cwd=None):
    """Return the completed launcher subprocess with captured text streams."""
    return subprocess.run(
        [str(root / "scripts" / "fablify-run"), module],
        input=json.dumps(event), text=True, capture_output=True,
        cwd=cwd or root, env={**os.environ, "FABLIFY_NO_NETWORK": "1", **(env or {})},
        timeout=5,
    )
