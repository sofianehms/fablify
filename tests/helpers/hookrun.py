"""Run hooks in memory or through the real launcher."""

from contextlib import redirect_stdout
from importlib import import_module
import io
import json
import os
from fnmatch import fnmatchcase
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


def registered_hooks():
    manifest = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
    for event, groups in manifest["hooks"].items():
        for group in groups:
            for hook in group["hooks"]:
                yield event, group.get("matcher", ""), hook


def hook_fixtures(event, matcher, cwd):
    fixtures = ROOT / "tests/fixtures/hooks"
    for path in sorted(fixtures.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload["hook_event_name"] != event:
            continue
        if matcher and not any(
            fnmatchcase(payload.get("tool_name", payload.get("source", "")), pattern)
            for pattern in matcher.split("|")
        ):
            continue
        payload["cwd"] = str(cwd)
        if "tool_input" in payload:
            file_path = payload["tool_input"]["file_path"]
            payload["tool_input"]["file_path"] = str(cwd / Path(file_path).name)
        yield path.stem, payload


def run_launcher(module, event, *, root=ROOT, env=None, cwd=None, raw=None):
    """Return the completed launcher subprocess with captured text streams."""
    return subprocess.run(
        [str(root / "scripts" / "fablify-run"), module],
        input=json.dumps(event) if raw is None else raw, text=True, capture_output=True,
        cwd=cwd or root, env={**os.environ, **(env or {}), "FABLIFY_NO_NETWORK": "1"},
        timeout=5,
    )
