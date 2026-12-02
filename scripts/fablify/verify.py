"""Run project verification on demand and report the findings."""

import argparse
import json
from pathlib import Path
import shlex
import time

from . import can_fail, gitutil, mutate, proc
from .config import load_config


def _report(root, base, config):
    timeout = config["stop_gate"]["timeout_s"]
    result = proc.run(shlex.split(config["test_cmd"]), cwd=root, timeout_s=timeout)
    report = {
        "tests": {
            "code": result.code,
            "output": proc.fence(proc.excerpt(result.output).removesuffix("\n"), "test output"),
            "timed_out": result.timed_out,
            "missing": result.missing,
        },
        "can_fail": {"status": "skipped", "reason": "no Git commit to compare against"},
        "suspect_tests": [],
        "mutation": None,
        "surviving_mutants": [],
    }
    if base:
        changed = gitutil.changed_files(root, base)
        replay = can_fail.analyze(root, base, changed, config, time.monotonic() + timeout)
        report["can_fail"] = replay
        report["suspect_tests"] = [
            file for file, status in replay.get("files", {}).items() if status == "suspicious"
        ]
        if config["mutation"]["enabled"] and not result.missing:
            try:
                mutation = mutate.analyze(root, base, config)
            except (OSError, ValueError, RuntimeError) as error:
                report["mutation_error"] = str(error)
            else:
                report["mutation"] = mutation
                report["surviving_mutants"] = [
                    mutant for mutant in mutation["mutants"] if mutant["status"] == "survived"
                ]
    return report


def _print_text(report):
    if "message" in report:
        print(report["message"])
        return

    tests = report["tests"]
    print(f'Tests exited with code {tests["code"]}.')
    if tests["timed_out"]:
        print("The test command timed out.")
    if tests["missing"]:
        print("The test command executable was not found.")
    print(tests["output"])

    print("Suspect tests:")
    replay = report["can_fail"]
    if replay["status"] == "skipped":
        print(f'  Replay skipped ({replay["reason"]}).')
    else:
        for file in report["suspect_tests"]:
            print(f"  {file}")
        if not report["suspect_tests"]:
            print("  None reported.")
        for file, status in replay["files"].items():
            if status == "unknown":
                print(f"  Replay inconclusive for {file}.")

    print("Surviving mutants:")
    mutation = report["mutation"]
    if "mutation_error" in report:
        print(f'  Mutation failed ({report["mutation_error"]}).')
    elif mutation is None:
        print("  Mutation skipped.")
    else:
        for mutant in report["surviving_mutants"]:
            print(f'  {mutant["file"]}:{mutant["line"]} ({mutant["operator"]})')
        if not report["surviving_mutants"]:
            print("  None reported.")
        if mutation["budget_exhausted"]:
            print("  Mutation budget exhausted.")


def main(argv):
    """Print a verification report for the current project."""
    parser = argparse.ArgumentParser(prog="fablify-run verify")
    parser.add_argument("--base", help="base revision for replay and mutation (default: HEAD)")
    parser.add_argument("--text", action="store_true", help="print a human-readable report")
    args = parser.parse_args(argv)
    cwd = Path.cwd()
    root = gitutil.toplevel(cwd)
    config, _ = load_config(root or cwd)
    if not config["test_cmd"]:
        report = {"message": "No test command configured. Run /fablify:init to set test_cmd."}
    else:
        try:
            if root is None and args.base is not None:
                parser.error("--base requires a Git repository")
            base = gitutil.head(root) if root else ""
            if args.base is not None:
                base = gitutil.resolve_commit(root, args.base)
        except RuntimeError as error:
            parser.error(str(error))
        report = _report(root or cwd, base, config)
    if args.text:
        _print_text(report)
    else:
        print(json.dumps(report))
