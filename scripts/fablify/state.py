"""Store project and session state with atomic JSON replacement."""

import fcntl
import json
import os
from pathlib import Path
import re
import tempfile

from .paths import fablify_dir, read_text


LOG_LIMIT = 1024 * 1024


def state_dir(root):
    """Return the state directory without creating it."""
    return fablify_dir(root) / "state"


def session_dir(root, session_id):
    """Return a session directory after validating its identifier."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
        raise ValueError("Invalid session identifier")
    return state_dir(root) / "sessions" / session_id


def _replace(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)


def _prepare(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for parent in path.parents:
        if parent.name == "state" and parent.parent.name == ".fablify":
            ignore = parent / ".gitignore"
            if not ignore.exists():
                _replace(ignore, b"*\n")
            break
    return path


def read_json(path, default=None):
    """Read a JSON snapshot, returning default when the file is absent."""
    try:
        return json.loads(read_text(path))
    except FileNotFoundError:
        return default


def write_json(path, value):
    """Publish a complete JSON snapshot by replacing the destination."""
    content = (json.dumps(value) + "\n").encode("utf-8")
    _replace(_prepare(path), content)


def append_jsonl(path, value):
    """Append a record, keeping at most one previous log on rotation."""
    record = (json.dumps(value) + "\n").encode("utf-8")
    if len(record) > LOG_LIMIT:
        raise ValueError("Log record exceeds the size limit")
    path = _prepare(path)
    with path.with_name(path.name + ".lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            size = 0
        if size + len(record) > LOG_LIMIT:
            os.replace(path, path.with_name(path.name + ".1"))
        with path.open("ab") as log:
            log.write(record)
