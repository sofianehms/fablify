"""Run the red and green checks and track the project's last failing run."""

import argparse
from pathlib import Path
import shlex
import time

from . import config, paths, proc, state
from .can_fail import targeted_command


def _record(path):
    try:
        record = state.read_json(path)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def recent_red(root, window_s):
    """Return whether the project has a red result within the configured window."""
    record = _record(state.state_dir(root) / "tdd.json")
    red_at = record.get("red_at") if record else None
    now = time.time()
    return type(red_at) in (int, float) and now - window_s <= red_at <= now


def main(argv):
    parser = argparse.ArgumentParser(prog="fablify-run tdd")
    commands = parser.add_subparsers(dest="action", required=True)
    red = commands.add_parser("red", help="Run tests and record a failing result")
    red.add_argument("files", nargs="*")
    commands.add_parser("green", help="Run the full test command and clear red on success")
    commands.add_parser("status", help="Report whether a recent red result exists")
    args = parser.parse_args(argv)
    root = paths.project_root(Path.cwd())
    settings, _ = config.load_config(root)
    path = state.state_dir(root) / "tdd.json"

    if args.action == "status":
        if recent_red(root, settings["tdd"]["red_window_s"]):
            print("A recent failing test is recorded.")
        else:
            print("No recent failing test is recorded.")
        return 0

    files = args.files if args.action == "red" else []
    if files:
        command = targeted_command(settings, files)
        if command is None:
            print("Cannot target single test files. Set can_fail.run_cmd.")
            return 2
    else:
        try:
            command = shlex.split(settings["test_cmd"] or "")
        except ValueError:
            print("Unable to parse test_cmd.")
            return 2
        if not command:
            print("Set test_cmd before running tests.")
            return 2

    previous = _record(path) if args.action == "green" else None
    try:
        result = proc.run(command, cwd=root, timeout_s=settings["stop_gate"]["timeout_s"])
    except (OSError, ValueError):
        print("Unable to run the test command.")
        return 2
    print(proc.fence(result.output.removesuffix("\n"), "test output"))
    if result.missing or result.timed_out:
        print("Test command could not start." if result.missing else "Test command timed out.")
        return 2

    if args.action == "red":
        if result.code == 0:
            print("Tests passed. No red state recorded.")
            return 1
        with state.locked(path, blocking=True):
            state.write_json(path, {"red_at": time.time(), "files": files})
        print(f"Tests exited with code {result.code}. Red state recorded.")
        return 0

    if result.code:
        print(f"Tests exited with code {result.code}.")
        return 1
    if previous is not None:
        with state.locked(path, blocking=True):
            if _record(path) == previous:
                state.remove_json(path)
    print("Tests passed.")
    return 0
