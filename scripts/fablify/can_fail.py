"""Replay changed test files on a disposable checkout of the base revision."""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import tempfile
import time

from . import gitutil, globs, proc
from .config import load_config
from .paths import is_sensitive, project_root


_CANNOT_TARGET = "cannot target single test files; set can_fail.run_cmd"
_NON_CODE = {".md", ".txt", ".json"}


def targeted_command(cfg, files):
    """Return an argv for the given test paths, or None if targeting is unsupported."""
    files = [str(file) for file in files]
    modules = [".".join(PurePosixPath(file).with_suffix("").parts) for file in files]
    override = cfg["can_fail"].get("run_cmd")
    try:
        argv = shlex.split(override or cfg.get("test_cmd") or "")
    except ValueError:
        return None
    if not argv:
        return None
    if override:
        replacements = {"{files}": files, "{modules}": modules}
        if not replacements.keys() & set(argv):
            return None
        return [value for arg in argv for value in replacements.get(arg, [arg])]

    executable = PurePosixPath(argv[0]).name
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", executable) and argv[1:2] == ["-m"]:
        if argv[2:3] == ["unittest"]:
            return argv + modules
        if argv[2:3] == ["pytest"]:
            return argv + files
    if executable == "pytest" or argv[:3] == ["npx", "vitest", "run"] or argv[:2] == ["npx", "jest"]:
        return argv + files
    if argv[:2] == ["npm", "test"]:
        return argv + ["--"] + files
    return None


def _copy_test(root, worktree, file):
    source = root / file
    destination = worktree / file
    if (not source.resolve().is_relative_to(root) or is_sensitive(source)
            or not source.is_file() or not destination.parent.resolve().is_relative_to(worktree)):
        raise OSError("Unable to copy test file")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        destination.unlink()
    if destination.exists() and not destination.is_file():
        raise OSError("Unable to replace test file")
    shutil.copy2(source, destination)


def _replay(worktree, command, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "unknown"
    try:
        result = proc.run(command, cwd=worktree, timeout_s=remaining)
    except (OSError, ValueError):
        return "unknown"
    if result.timed_out or result.missing:
        return "unknown"
    return "can_fail" if result.code else "suspicious"


def analyze(root, base, changed, cfg, deadline):
    """Return replay statuses by test file using an absolute monotonic deadline."""
    tests = []
    production_changed = False
    for file in sorted(set(changed)):
        path = PurePosixPath(file)
        if path.is_absolute() or ".." in path.parts or path.parts[:1] == (".fablify",):
            continue
        if any(globs.match(file, pattern) for pattern in cfg["can_fail"]["test_globs"]):
            tests.append(file)
        elif path.suffix.lower() not in _NON_CODE:
            production_changed = True

    if not tests or not production_changed:
        reason = "no production files changed" if tests else "no test files changed"
        return {"status": "skipped", "reason": reason}

    commands = {file: targeted_command(cfg, [file]) for file in tests}
    if any(command is None for command in commands.values()):
        return {"status": "skipped", "reason": _CANNOT_TARGET}

    statuses = dict.fromkeys(tests, "unknown")
    result = {"status": "completed", "files": statuses}
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return result

    root = Path(root).resolve()
    with tempfile.TemporaryDirectory(prefix="fablify-canfail-") as directory:
        worktree = Path(directory).resolve()
        added = False
        try:
            try:
                gitutil.worktree_add(root, worktree, base, timeout_s=remaining)
            except (OSError, RuntimeError):
                return result
            added = True
            dependencies = root / "node_modules"
            link = worktree / dependencies.name
            if dependencies.is_dir():
                if link.is_symlink() or link.is_file():
                    link.unlink()
                elif link.is_dir():
                    shutil.rmtree(link)
                link.symlink_to(dependencies, target_is_directory=True)
            copied = []
            for file in tests:
                if time.monotonic() >= deadline:
                    break
                try:
                    _copy_test(root, worktree, file)
                except OSError:
                    continue
                copied.append(file)
            for file in copied:
                statuses[file] = _replay(worktree, commands[file], deadline)
        finally:
            try:
                gitutil.worktree_remove(root, worktree)
            except RuntimeError:
                if added:
                    raise
    return result


def main(argv):
    """Print the replay results for the current project."""
    parser = argparse.ArgumentParser(prog="fablify-run can_fail")
    parser.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    root = project_root(Path.cwd())
    cfg, _ = load_config(root)
    deadline = time.monotonic() + cfg["stop_gate"]["timeout_s"]
    changed = gitutil.changed_files(root, args.base)
    print(json.dumps(analyze(root, args.base, changed, cfg, deadline)))
