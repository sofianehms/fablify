"""Verify changed worktrees before allowing a turn to end."""

import os
from pathlib import Path
import shlex

from . import gitutil, proc, state
from .config import load_config
from .hookio import run_hook


def _warning(message):
    return {"systemMessage": message}


def _no_repository(cwd, session_id):
    if session_id:
        notice = state.session_dir(cwd, session_id) / "stop_gate_no_git.json"
        with state.locked(notice):
            if state.read_json(notice, False):
                return None
            state.write_json(notice, True)
    return _warning("Stop gate needs a git repository")


def _verify(root, path, command, settings, active):
    gate = state.read_json(path, {})
    if not active and gate.get("consecutive_blocks", 0):
        gate["consecutive_blocks"] = 0
        state.write_json(path, gate)

    revision = gitutil.head(root)
    fingerprint = gitutil.fingerprint(root, revision=revision)
    if fingerprint == gate.get("last_green_fp"):
        return None
    blocks = gate.get("consecutive_blocks", 0)
    if blocks >= settings["max_blocks"]:
        return _warning(f"verification unresolved after {blocks} attempts")
    if active and fingerprint == gate.get("last_red_fp"):
        return _warning("Stop gate verification remains unresolved. Files have not changed since the last failure.")

    argv = shlex.split(command)
    result = proc.run(argv, cwd=root, timeout_s=settings["timeout_s"])
    if result.timed_out:
        return _warning(f"Stop gate test command timed out after {settings['timeout_s']} s.")
    if result.missing:
        return _warning("Stop gate test command not found.")
    if result.code != 0:
        gate.update(last_red_fp=fingerprint, consecutive_blocks=blocks + 1)
        state.write_json(path, gate)
        output = proc.fence(proc.excerpt(result.output).removesuffix("\n"), "test output")
        return {"decision": "block", "reason": f"`{command}` exited with code {result.code}.\n{output}"}

    gate.update(last_green_fp=fingerprint, last_green_head=revision, consecutive_blocks=0)
    state.write_json(path, gate)
    return None


def handle(event):
    """Run the configured check and return the Stop hook decision."""
    cwd = Path(event.get("cwd") or os.getcwd()).resolve()
    root = gitutil.toplevel(cwd)
    config, _ = load_config(root or cwd)
    command = config["test_cmd"]
    settings = config["stop_gate"]
    if not settings["enabled"] or not command:
        return None
    if root is None:
        return _no_repository(cwd, event.get("session_id"))

    path = state.state_dir(root) / "gate.json"
    with state.locked(path):
        return _verify(root, path, command, settings, event.get("stop_hook_active", False))


def main(argv):
    return run_hook("stop_gate", handle)
