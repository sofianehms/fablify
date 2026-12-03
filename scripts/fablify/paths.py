"""Resolve project paths and screen sensitive files before reading."""

from __future__ import annotations

from contextlib import contextmanager
import os
from os import PathLike
from pathlib import Path
import stat
from typing import Iterator, TextIO

from .gitutil import toplevel


def project_root(cwd: str | PathLike) -> Path:
    """Return the Git worktree root, or cwd when Git cannot resolve one."""
    cwd = Path(cwd).resolve()
    return toplevel(cwd) or cwd


def fablify_dir(root: str | PathLike) -> Path:
    """Return the project's Fablify directory."""
    return Path(root) / ".fablify"


def is_sensitive(path: str | PathLike) -> bool:
    """Recognize private paths, including symlinks to sensitive files."""
    path = Path(path).expanduser()
    return _sensitive_parts(path) or _sensitive_parts(path.resolve())


def _sensitive_parts(candidate):
    for part in candidate.parts:
        name = part.casefold()
        if name.startswith((".env", "credentials.")) or name in {
            ".ssh", ".claude", "credentials", ".credentials", ".netrc", ".npmrc",
        }:
            return True
    return False


def read_text(path: str | PathLike, *, newline: str | None = None) -> str:
    """Read UTF-8 text after refusing sensitive paths."""
    path = Path(path).expanduser()
    if is_sensitive(path):
        raise PermissionError("Sensitive file")
    with path.open(encoding="utf-8", newline=newline) as stream:
        return stream.read()


@contextmanager
def open_project_text(
    root: str | PathLike, path: Path, *, errors: str = "strict", newline: str | None = None,
) -> Iterator[TextIO]:
    """Open a regular project file without following symlinks below the root."""
    root = Path(root)
    relative = path.relative_to(root)
    if not relative.parts or ".." in relative.parts or _sensitive_parts(path):
        raise PermissionError("Expected a readable project path")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, flags)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)

    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("Expected a regular project file")
        with os.fdopen(fd, encoding="utf-8", errors=errors, newline=newline, closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)
