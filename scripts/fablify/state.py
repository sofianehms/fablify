"""Store project and session state with atomic JSON replacement."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Iterator
from uuid import uuid4

from .paths import fablify_dir, open_project_text, read_text


LOG_LIMIT = 1024 * 1024


def state_dir(root: str | os.PathLike) -> Path:
    """Return the state directory without creating it."""
    return fablify_dir(root) / "state"


def session_dir(root: str | os.PathLike, session_id: str) -> Path:
    """Return a session directory after validating its identifier."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
        raise ValueError("Invalid session identifier")
    return state_dir(root) / "sessions" / session_id


def _entry(directory: int, name: str) -> os.stat_result | None:
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise PermissionError("State entries must be regular files")
    return info


def _replace(directory: int, name: str, content: bytes, *, preserve_mode: bool = False) -> None:
    temporary = f".{uuid4().hex}.tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            info = _entry(directory, name)
            if preserve_mode and info is not None:
                stream.flush()
                os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


@contextmanager
def _prepare(path: Path) -> Iterator[int]:
    # Walk from the anchor so each lookup refuses symlinks, even if a parent
    # is swapped while a write is in progress.
    path = path.absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags)
    try:
        previous = None
        for part in path.parent.parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=directory)
            except FileNotFoundError:
                try:
                    os.mkdir(part, dir_fd=directory)
                except FileExistsError:
                    pass
                child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
            if previous == ".fablify" and part == "state" and _entry(directory, ".gitignore") is None:
                _replace(directory, ".gitignore", b"*\n")
            previous = part
        yield directory
    finally:
        os.close(directory)


def _open_append(directory: int, name: str) -> int:
    _entry(directory, name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, 0o666, dir_fd=directory)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise PermissionError("State logs and locks must be regular files with one link")
    return fd


def read_json(path: str | os.PathLike, default: Any = None) -> Any:
    """Read a JSON snapshot, returning default when the file is absent."""
    try:
        return json.loads(read_text(path))
    except FileNotFoundError:
        return default


def read_project_json(root: str | os.PathLike, path: Path, default: Any = None) -> Any:
    """Read a regular project snapshot, returning default when absent."""
    try:
        with open_project_text(root, path) as stream:
            return json.load(stream)
    except FileNotFoundError:
        return default


def write_json(path: str | os.PathLike, value: Any) -> None:
    """Publish a complete JSON snapshot by replacing the destination."""
    write_text(path, json.dumps(value) + "\n")


def remove_json(path: Path) -> None:
    """Remove a JSON snapshot if present."""
    with _prepare(path) as directory:
        if _entry(directory, path.name) is not None:
            os.unlink(path.name, dir_fd=directory)


def write_text(path: str | os.PathLike, text: str, *, preserve_mode: bool = False) -> None:
    """Publish a UTF-8 snapshot, optionally retaining the destination mode."""
    path = Path(path)
    with _prepare(path) as directory:
        _replace(directory, path.name, text.encode("utf-8"), preserve_mode=preserve_mode)


@contextmanager
def locked(path: Path, *, blocking: bool = False) -> Iterator[None]:
    """Hold an exclusive lock alongside a state file."""
    with _prepare(path) as directory:
        lock_fd = _open_append(directory, path.name + ".lock")
        with os.fdopen(lock_fd, "ab") as lock:
            flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(lock, flags)
            yield


def append_jsonl(
    path: str | os.PathLike, value: Any, *, rotate: bool = True, blocking: bool = False,
) -> None:
    """Append under a lock and optionally rotate at the log size limit."""
    path = Path(path)
    record = (json.dumps(value) + "\n").encode("utf-8")
    if rotate and len(record) > LOG_LIMIT:
        raise ValueError("Log record exceeds the size limit")
    with _prepare(path) as directory:
        lock_fd = _open_append(directory, path.name + ".lock")
        with os.fdopen(lock_fd, "ab") as lock:
            flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(lock, flags)
            rotated = path.name + ".1"
            if rotate:
                _entry(directory, rotated)
            log_fd = _open_append(directory, path.name)
            with os.fdopen(log_fd, "ab") as log:
                if not rotate or os.fstat(log.fileno()).st_size + len(record) <= LOG_LIMIT:
                    log.write(record)
                    return
            os.replace(path.name, rotated, src_dir_fd=directory, dst_dir_fd=directory)
            log_fd = _open_append(directory, path.name)
            with os.fdopen(log_fd, "ab") as log:
                log.write(record)
