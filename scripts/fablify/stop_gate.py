"""Verify changed worktrees before allowing a turn to end."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import time

from . import can_fail, gitutil, journal, mutate, proc, scope, state, transcript
from .config import load_config
from .hookio import log_error, run_hook


def _warning(message):
    return {"systemMessage": message}


def _no_repository(cwd, session_id):
    if session_id:
        notice = state.session_dir(cwd, session_id) / "stop_gate_no_git.json"
        with state.locked(notice):
            if state.read_project_json(cwd, notice, False):
                return None
            state.write_json(notice, True)
    return _warning("Stop gate needs a git repository")


def _check_can_fail(root, config, gate, base, fingerprint, deadline) -> dict[str, str] | None:
    """Update replay state in gate and return an optional Stop response."""
    changed = gitutil.changed_files(root, base)
    files = can_fail.analyze(root, base, changed, config, deadline).get("files", {})
    new_pairs = []
    reasons = []
    warnings = []
    seen = gate.get("can_fail_seen", [])
    for file, status in files.items():
        if status != "suspicious":
            continue
        message = (f"{file} passes on the previous code and does not test the change. "
                   "Make it fail first or explain why it passes.")
        pair = [file, fingerprint]
        first_flag = pair not in seen
        if first_flag:
            new_pairs.append(pair)
        if first_flag and config["can_fail"]["block_first"]:
            reasons.append(message)
        else:
            warnings.append(message)

    if reasons or warnings:
        gate["can_fail_warning"] = "\n".join(reasons + warnings)
        gate["can_fail_seen"] = (seen + new_pairs)[-200:]
    if new_pairs:
        journal.record(root, "cannot_fail", [file for file, _ in new_pairs])
    if "unknown" in files.values():
        warnings.append("Could not determine whether some changed tests can fail.")

    response = {}
    if reasons:
        response.update(decision="block", reason="\n".join(reasons))
    if warnings:
        response["systemMessage"] = "\n".join(warnings)
    return response or None


def _mutation_warning(root, config, base, deadline):
    if deadline - time.monotonic() < 30:
        return None
    try:
        result = mutate.analyze(root, base, config, deadline=deadline)
    except (OSError, ValueError, RuntimeError) as error:
        log_error("stop_gate", error, root)
        return None
    survivors = [
        f'{mutant["file"]}:{mutant["line"]} ({mutant["operator"]})'
        for mutant in result["mutants"] if mutant["status"] == "survived"
    ]
    if survivors:
        journal.record(root, "survived_mutant", survivors)
        return "Surviving mutants:\n" + "\n".join(survivors)
    return None


def _verify(root, path, config, active, started):
    command = config["test_cmd"]
    settings = config["stop_gate"]
    gate = state.read_project_json(root, path, {})
    if not active and gate.get("consecutive_blocks", 0):
        gate["consecutive_blocks"] = 0
        state.write_json(path, gate)

    revision = gitutil.head(root)
    fingerprint = gitutil.fingerprint(root, revision=revision)
    if fingerprint == gate.get("last_green_fp"):
        if config["can_fail"]["enabled"] and gate.get("can_fail_warning"):
            return _warning(gate["can_fail_warning"])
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
    recorded_at = datetime.now(timezone.utc).isoformat()
    if result.code != 0:
        gate.update(last_red_fp=fingerprint, last_red=recorded_at, consecutive_blocks=blocks + 1)
        state.write_json(path, gate)
        try:
            files = gitutil.changed_files(root, gate.get("last_green_head") or revision)
        except RuntimeError as error:
            log_error("stop_gate", error, root)
            files = []
        journal.record(root, "red_gate", files)
        output = proc.fence(proc.excerpt(result.output).removesuffix("\n"), "test output")
        reason = f"`{command}` exited with code {result.code}.\n{output}"
        if blocks == 1 and config["review"]["auto"] == "on_repeated_red":
            reason += "\nConsider running /fablify:review."
        return {"decision": "block", "reason": reason}

    gate.pop("can_fail_warning", None)
    response = None
    replay_enabled = config["can_fail"]["enabled"]
    mutation_in_gate = config["mutation"]["in_stop_gate"]
    if replay_enabled or mutation_in_gate:
        dirty = gitutil.is_dirty(root)
        base = revision if dirty else gate.get("last_green_head")
        if base and (dirty or base != revision):
            deadline = started + settings["timeout_s"]
            if replay_enabled:
                response = _check_can_fail(root, config, gate, base, fingerprint, deadline - 30)
            if mutation_in_gate:
                warning = _mutation_warning(root, config, base, deadline)
                if warning:
                    response = response or {}
                    previous = response.get("systemMessage")
                    response["systemMessage"] = f"{previous}\n{warning}" if previous else warning
    blocked = response and response.get("decision") == "block"
    gate.update(last_green_fp=fingerprint, last_green_head=revision, last_green=recorded_at,
                consecutive_blocks=blocks + 1 if blocked else 0)
    state.write_json(path, gate)
    return response


def _require_proof(root, cwd, event):
    transcript_path = event.get("transcript_path")
    if event.get("stop_hook_active") or not isinstance(transcript_path, str) or not transcript_path:
        return None

    entries = transcript.read_entries(cwd / transcript_path)
    if not entries:
        return None
    message = event.get("last_assistant_message")
    if not isinstance(message, str) or not message.strip():
        message = next((entry["text"] for entry in reversed(entries) if entry["type"] == "text"), "")
    if not transcript.claims_success(message) or transcript.has_test_evidence(entries):
        return None

    path = state.state_dir(root) / "gate.json"
    with state.locked(path):
        gate = state.read_project_json(root, path, {})
        # A fresh Stop starts a new attempt sequence.
        gate["consecutive_blocks"] = 1
        state.write_json(path, gate)
    return {
        "decision": "block",
        "reason": "Run the tests and show the output as proof, or state that no tests exist.",
    }


def _verification_response(root, cwd, config, event, started):
    command = config["test_cmd"]
    settings = config["stop_gate"]
    if not settings["enabled"]:
        return None
    if not command:
        return _require_proof(root or cwd, cwd, event)
    if root is None:
        return _no_repository(cwd, event.get("session_id"))

    path = state.state_dir(root) / "gate.json"
    with state.locked(path):
        return _verify(root, path, config, event.get("stop_hook_active", False), started)


def _scope_warning(root, config):
    files = scope.out_of_scope(root, config)
    if not files:
        return None

    fingerprint = hashlib.sha256(json.dumps(files).encode("ascii")).hexdigest()
    path = state.state_dir(root) / "gate.json"
    with state.locked(path):
        gate = state.read_project_json(root, path, {})
        seen = gate.setdefault("scope_seen", [])
        if fingerprint in seen:
            return None
        seen.append(fingerprint)
        state.write_json(path, gate)
        scope.record_findings(root, files)

    message = "Out of scope: " + ", ".join(files[:10])
    if len(files) > 10:
        message += f" (+{len(files) - 10} more)"
    return message


def handle(event):
    """Return the Stop hook decision and any new scope warning."""
    started = time.monotonic()
    cwd = Path(event.get("cwd") or os.getcwd()).resolve()
    root = gitutil.toplevel(cwd)
    config, _ = load_config(root or cwd)
    response = _verification_response(root, cwd, config, event, started)
    if root is None or (response and response.get("decision") == "block"):
        return response

    try:
        warning = _scope_warning(root, config)
    except (OSError, ValueError, RuntimeError) as error:
        log_error("stop_gate", error, root)
    else:
        if warning:
            previous = (response or {}).get("systemMessage")
            return _warning(f"{previous}\n{warning}" if previous else warning)
    return response


def main(argv):
    return run_hook("stop_gate", handle)
