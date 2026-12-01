"""Resolve project paths and screen sensitive files before reading."""

from __future__ import annotations

from os import PathLike
from pathlib import Path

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
