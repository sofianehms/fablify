"""Track, verify, apply, and remove sequential candidate worktrees."""

import argparse
import hashlib
import json
from pathlib import Path
import shlex
from uuid import uuid4

from . import gitutil, proc, state
from .config import load_config


def _preflight(root, registry, run, requested):
    config, _ = load_config(root)
    settings = config["best_of"]
    if not config["test_cmd"]:
        raise ValueError("No test command configured. Run /fablify:init to set test_cmd.")
    if not settings["enabled"]:
        raise ValueError("Best-of is disabled by the effective profile or project settings.")
    if run is not None:
        raise ValueError("A best-of run already exists. Run cleanup before starting another.")
    if requested is not None and requested < 1:
        raise ValueError("The candidate count must be positive.")
    base = gitutil.head(root)
    if not base:
        raise ValueError("Best-of requires an existing Git commit.")
    if gitutil.is_dirty(root, include_fablify=True):
        raise ValueError("Commit or stash uncommitted changes before starting best-of.")
    n = min(requested or settings["default_n"], settings["max_n"])
    run = {
        "run_id": uuid4().hex,
        "base_head": base,
        "main_fingerprint": gitutil.fingerprint(root, revision=base),
        "n": n,
        "candidates": [],
    }
    state.write_json(registry, run)
    return {"ok": True, "n": n, "reason": None, "run_id": run["run_id"]}


def _candidate_path(root, path, worktrees):
    if path == root or not worktrees or path == worktrees[0] or path not in worktrees:
        raise ValueError("Expected a separate registered worktree of this repository.")
    return path


def _register(root, registry, run, index, worktree):
    if not 1 <= index <= run["n"]:
        raise ValueError("Candidate index is outside the run's attempt count.")
    path = (root / worktree).resolve()
    entries = run["candidates"]
    if any(entry["index"] == index or entry["worktree"] == str(path) for entry in entries):
        raise ValueError("Candidate index or worktree is already registered for this run.")
    _candidate_path(root, path, gitutil.worktree_paths(root))
    if gitutil.head(path) != run["base_head"]:
        raise ValueError("Candidate worktree must start from the recorded base commit.")
    entries.append({"index": index, "worktree": str(path), "status": "registered"})
    state.write_json(registry, run)
    return {"ok": True, "index": index, "status": "registered"}


def _check(root, registry, run, entry, path):
    config, _ = load_config(root)
    if not config["test_cmd"]:
        raise ValueError("No test command configured. Run /fablify:init to set test_cmd.")
    entry["status"] = "red"
    entry.pop("patch_digest", None)
    state.write_json(registry, run)
    patch = gitutil.worktree_patch(path, run["base_head"], registry.parent)
    result = proc.run(shlex.split(config["test_cmd"]), cwd=path,
                      timeout_s=config["stop_gate"]["timeout_s"])
    reason = None
    if result.timed_out:
        reason = "The test command timed out."
    elif result.missing:
        reason = "The test command executable was not found."
    elif result.code != 0:
        reason = "The test command failed."
    elif patch != gitutil.worktree_patch(path, run["base_head"], registry.parent):
        reason = "The test command changed the candidate patch."
    else:
        entry.update(status="green", patch_digest=hashlib.sha256(patch).hexdigest())
        state.write_json(registry, run)
    return {"ok": reason is None, "index": entry["index"], "status": entry["status"],
            "tests_exit_code": result.code, "reason": reason}


def _apply(root, registry, run, entry, path):
    if entry["status"] != "green":
        raise ValueError("Candidate must pass check before it can be applied.")
    patch = gitutil.worktree_patch(path, run["base_head"], registry.parent)
    if hashlib.sha256(patch).hexdigest() != entry["patch_digest"]:
        raise ValueError("Candidate changed after verification. Run check again.")
    if (gitutil.fingerprint(root) != run["main_fingerprint"]
            or gitutil.is_dirty(root, include_fablify=True)):
        raise ValueError("The main worktree changed after preflight.")
    gitutil.apply_worktree_patch(root, patch, registry.parent)
    return {"ok": True, "index": entry["index"]}


def _cleanup(root, registry, run):
    failures = []
    worktrees = gitutil.worktree_paths(root)
    for entry in run["candidates"] if run else ():
        path = Path(entry["worktree"])
        if path in worktrees:
            try:
                gitutil.worktree_remove(root, _candidate_path(root, path, worktrees))
            except (OSError, RuntimeError, ValueError):
                failures.append(entry["index"])
    gitutil.prune_worktrees(root)
    if failures:
        raise ValueError(f"Unable to remove candidates {failures}. Retry cleanup.")
    if run is not None:
        state.remove_json(registry)
    return {"ok": True}


def _run(args):
    root = gitutil.toplevel(Path.cwd())
    if root is None:
        raise ValueError("Best-of requires a Git worktree.")
    root = root.resolve()
    registry = state.state_dir(root) / "best-of.json"
    with state.locked(registry):
        run = state.read_project_json(root, registry)
        if args.command == "preflight":
            return _preflight(root, registry, run, args.n)
        if args.command == "cleanup":
            return _cleanup(root, registry, run)
        if run is None:
            raise ValueError("No active best-of run. Run preflight first.")
        if args.command == "register":
            return _register(root, registry, run, args.index, args.worktree)
        entry = next((item for item in run["candidates"] if item["index"] == args.index), None)
        if entry is None:
            raise ValueError("Candidate index is not registered.")
        path = _candidate_path(root, Path(entry["worktree"]), gitutil.worktree_paths(root))
        action = _check if args.command == "check" else _apply
        return action(root, registry, run, entry, path)


def main(argv):
    """Run one best-of operation and print its JSON result."""
    parser = argparse.ArgumentParser(prog="fablify-run best_of")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preflight").add_argument("--n", type=int)
    register = commands.add_parser("register")
    register.add_argument("index", type=int)
    register.add_argument("worktree")
    for command in ("check", "apply"):
        commands.add_parser(command).add_argument("index", type=int)
    commands.add_parser("cleanup")
    args = parser.parse_args(argv)
    try:
        result = _run(args)
    except (OSError, RuntimeError, ValueError) as error:
        result = {"ok": False, "reason": str(error)}
        if args.command == "preflight":
            result.update(n=None, run_id=None)
    print(json.dumps(result))
    return 0 if result["ok"] else 1
