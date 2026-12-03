"""Inspect Git worktrees and fingerprint their contents."""

import hashlib
import os
from pathlib import Path
import stat
import shutil
import tempfile
import time

from . import proc


_PATHS = ("--", ".", ":(top,exclude).fablify")
_MAX_HASHED_FILE = 1024 * 1024


def _git(cwd, *args, timeout_s=5, env=None):
    return proc.run(
        ["git", *args], cwd=cwd, timeout_s=timeout_s,
        output_limit=None, decode_errors="surrogateescape", env=env,
    )


def _output(root, *args, timeout_s=5, env=None):
    result = _git(root, *args, timeout_s=timeout_s, env=env)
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
        prune_worktrees(root)


def worktree_paths(root):
    """List registered worktree paths, with the primary worktree first."""
    output = _output(root, "worktree", "list", "--porcelain", "-z")
    return [Path(field[9:]).resolve() for field in output.split("\0")
            if field.startswith("worktree ")]


def prune_worktrees(root):
    """Prune stale worktree registrations."""
    _output(root, "worktree", "prune")


def worktree_patch(root, base, scratch):
    """Build a binary patch from a disposable copy of the candidate index."""
    index = Path(_output(root, "rev-parse", "--git-path", "index").removesuffix("\n"))
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        snapshot = Path(directory) / "index"
        env = {**os.environ, "GIT_INDEX_FILE": str(snapshot)}
        try:
            shutil.copyfile(root / index, snapshot)
        except FileNotFoundError:
            _output(root, "read-tree", "HEAD", env=env)
        _output(root, "add", "--all", "--", ".", env=env)
        return _output(
            root, "diff", "--cached", "--binary", "--full-index", "--no-ext-diff",
            "--no-textconv", "--no-color", "--no-renames", "--src-prefix=a/",
            "--dst-prefix=b/", base, "--", ".", env=env,
        ).encode("utf-8", errors="surrogateescape")


def apply_worktree_patch(root, patch, scratch):
    """Check and apply a binary patch to the worktree and index."""
    if patch:
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            path = Path(directory) / "candidate.patch"
            path.write_bytes(patch)
            _output(root, "apply", "--check", "--3way", "--whitespace=nowarn", "--", str(path))
            _output(root, "apply", "--3way", "--whitespace=nowarn", "--", str(path))


def is_dirty(root, *, include_fablify=False):
    """Return whether Git reports changes within the changed-file path scope."""
    paths = ("--", ".") if include_fablify else _PATHS
    return bool(_output(root, "status", "--porcelain=v1", "--untracked-files=normal", *paths))


def toplevel(cwd):
    """Return the worktree root if Git can resolve it."""
    result = _git(cwd, "rev-parse", "--show-toplevel", timeout_s=1)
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


def _untracked(root, *, timeout_s=5):
    output = _output(root, "ls-files", "-z", "--others", "--exclude-standard", *_PATHS,
                     timeout_s=timeout_s)
    return output.split("\0")[:-1]


def _diff(root, base, *args, paths=_PATHS, timeout_s=5):
    if not base:
        base = _output(root, "hash-object", "-t", "tree", "--stdin").strip()
    return _output(root, "diff", "--no-ext-diff", "--no-textconv", *args, base,
                   *paths, timeout_s=timeout_s)


def changed_files(root, base, *, timeout_s=5):
    """Return sorted added, modified, and untracked paths relative to root."""
    deadline = time.monotonic() + timeout_s
    tracked = _diff(root, base, "--name-only", "-z", "--no-renames", "--diff-filter=AMT",
                    timeout_s=timeout_s)
    untracked = _untracked(root, timeout_s=max(0, deadline - time.monotonic()))
    return sorted(set(tracked.split("\0")[:-1]) | set(untracked))


def resolve_commit(root, ref, *, timeout_s=5):
    """Resolve a revision to a commit before passing it to Git diff."""
    return _output(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}",
                   timeout_s=timeout_s).strip()


def deleted_files(root, base, *, timeout_s=5):
    """Return paths removed from the working tree since base."""
    return _diff(root, base, "--name-only", "-z", "--no-renames", "--diff-filter=D",
                 timeout_s=timeout_s).split("\0")[:-1]


def file_diff(root, base, file, *, timeout_s=5):
    """Return the zero-context patch for a literal path."""
    return _diff(root, base, "--unified=0", "--inter-hunk-context=0", "--no-renames", "--no-color",
                 "--output-indicator-new=+", paths=("--", f":(literal){file}"),
                 timeout_s=timeout_s)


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
