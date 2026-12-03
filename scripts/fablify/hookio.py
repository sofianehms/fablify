"""Read hook events and return JSON responses without blocking on errors."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any, Callable, Mapping

from . import paths, state


EVENT_LIMIT = 10 * 1024 * 1024
PLUGIN_DIR = Path(__file__).parent.parent.resolve()


def log_error(name: str, error: Exception, root: Path) -> None:
    """Record a failure without including event content or exception messages."""
    try:
        location = {}
        frame = error.__traceback__
        while frame:
            filename = Path(frame.tb_frame.f_code.co_filename)
            if filename.is_absolute() and filename.is_relative_to(PLUGIN_DIR):
                location = {"file": str(filename.relative_to(PLUGIN_DIR)), "line": frame.tb_lineno}
            frame = frame.tb_next
        state.append_jsonl(state.state_dir(root) / "errors.log", {
            "date": datetime.now(timezone.utc).isoformat(),
            "hook": name,
            "type": type(error).__name__,
            **location,
        })
    except Exception:
        # Logging failures must not suppress the hook response.
        pass


def fail_open(name: str, error: Exception, event: Mapping[str, Any]) -> int:
    """Log the failure and return a nonblocking hook response."""
    if os.environ.get("FABLIFY_DEBUG") == "1":
        raise error

    try:
        log_error(name, error, paths.project_root(event.get("cwd") or os.getcwd()))
    except Exception:
        pass
    print(json.dumps({"systemMessage": "Fablify: hook failed."}))
    return 0


def run_hook(name: str, handler: Callable[[dict[str, Any]], dict[str, Any] | None]) -> int:
    """Read one bounded JSON event, call handler and print its response."""
    event = {}
    try:
        payload = sys.stdin.buffer.read(EVENT_LIMIT + 1)
        if len(payload) > EVENT_LIMIT:
            raise ValueError("Hook event exceeds the size limit")
        decoded = json.loads(payload.decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("Expected a JSON object")
        event = decoded
        response = handler(event)
        if response is not None:
            if not isinstance(response, dict):
                raise TypeError("Expected a JSON object or None")
            print(json.dumps(response))
    except Exception as error:
        return fail_open(name, error, event)
    return 0
