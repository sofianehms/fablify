"""Inspect Git worktrees and fingerprint their contents."""

import hashlib
import os
from pathlib import Path
import stat

from . import proc


_PATHS = ("--", ".", ":(top,exclude).fablify")
_MAX_HASHED_FILE = 1024 * 1024


def _git(cwd, *args, timeout_s=5):
    return proc.run(
        ["git", *args], cwd=cwd, timeout_s=timeout_s,
        output_limit=None, decode_errors="surrogateescape",
    )


def _output(root, *args, timeout_s=5):
    result = _git(root, *args, timeout_s=timeout_s)
    if result.timed_out or result.code != 0:
        raise RuntimeError(f"Git {args[0]} failed")
    return result.output


def worktree_add(root, path, base, *, timeout_s=5):
    """Check out base in a new detached worktree."""
    _output(root, "worktree", "add", "--detach", "--", str(path), base,
            timeout_s=timeout_s)


def worktree_remove(root, path):
    """Force-remove a disposable worktree and prune stale registrations."""
    try:
        _output(root, "worktree", "remove", "--force", "--", str(path))
    finally:
        _output(root, "worktree", "prune")


def is_dirty(root):
    """Return whether Git reports staged, unstaged, or untracked changes."""
    return bool(_output(root, "status", "--porcelain=v1", "--untracked-files=normal"))


def toplevel(cwd):
    """Return the worktree root if Git can resolve it."""
    result = _git(cwd, "rev-parse", "--show-toplevel", timeout_s=0.25)
    if not result.timed_out and result.code == 0 and result.output:
        return Path(result.output.removesuffix("\n"))
    return None


def head(root):
    """Return the current commit, or an empty string on an unborn branch."""
    result = _git(root, "rev-parse", "--verify", "--quiet", "HEAD")
    if not result.timed_out:
        if result.code == 0:
            return result.output.strip()
        if result.code == 1:
            return ""
    raise RuntimeError("Unable to resolve HEAD")


def _untracked(root):
    output = _output(root, "ls-files", "-z", "--others", "--exclude-standard", *_PATHS)
    return output.split("\0")[:-1]


def _diff(root, base, *args):
    if not base:
        base = _output(root, "hash-object", "-t", "tree", "--stdin").strip()
    return _output(root, "diff", "--no-ext-diff", "--no-textconv", *args, base, *_PATHS)


def changed_files(root, base):
    """Return sorted added, modified, and untracked paths relative to root."""
    tracked = _diff(root, base, "--name-only", "-z", "--no-renames", "--diff-filter=AMT")
    return sorted(set(tracked.split("\0")[:-1]) | set(_untracked(root)))


def _file_signature(path):
    info = path.lstat()
    if info.st_size > _MAX_HASHED_FILE:
        return info.st_size, str(info.st_mtime_ns)
    if stat.S_ISLNK(info.st_mode):
        content = os.fsencode(os.readlink(path))
    else:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Expected a regular untracked file")
            content = stream.read(_MAX_HASHED_FILE + 1)
            if info.st_size > _MAX_HASHED_FILE or len(content) > _MAX_HASHED_FILE:
                info = os.fstat(stream.fileno())
                return info.st_size, str(info.st_mtime_ns)
    return info.st_size, hashlib.sha256(content).hexdigest()


def fingerprint(root, *, revision=None):
    """Hash HEAD, Git status and diff, and the untracked file signatures."""
    root = Path(root)
    if revision is None:
        revision = head(root)
    digest = hashlib.sha256()

    def add(value):
        data = value.encode("utf-8", errors="surrogateescape")
        digest.update(str(len(data)).encode("ascii") + b":")
        digest.update(data)

    add(revision)
    add(_output(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", *_PATHS))
    add(_diff(root, revision, "--binary"))
    for name in sorted(_untracked(root)):
        size, signature = _file_signature(root / name)
        add(name)
        add(str(size))
        add(signature)
    return digest.hexdigest()
