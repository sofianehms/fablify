"""Resolve project paths and screen sensitive files before reading."""

from __future__ import annotations

from os import PathLike
from pathlib import Path

from . import proc


def project_root(cwd: str | PathLike) -> Path:
    """Return the Git worktree root, or cwd when Git cannot resolve one."""
    cwd = Path(cwd).resolve()
    result = proc.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, timeout_s=0.25)
    if result.code == 0 and result.output.rstrip("\n"):
        return Path(result.output.rstrip("\n"))
    return cwd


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


def read_text(path: str | PathLike) -> str:
    """Read UTF-8 text after refusing sensitive paths."""
    path = Path(path).expanduser()
    if is_sensitive(path):
        raise PermissionError("Sensitive file")
    return path.read_text(encoding="utf-8")
