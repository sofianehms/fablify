"""Validate plans and track progress in the active plan."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from . import gitutil, state
from .paths import fablify_dir, project_root, read_text


_SECTIONS = ("Goal", "Acceptance criteria", "Out of scope", "Allowed files", "Steps")
_CRITERION = re.compile(r"- \[([ xX])\] (AC[0-9]+): (\S.*)")
_STEP = re.compile(r"- \[([ xX])\] (S[0-9]+): (\S.*?) \(verify: (\S.*)\)")


def _checklist(rows, pattern, section):
    entries = []
    identifiers = set()
    for index, line in rows:
        match = pattern.fullmatch(line)
        if not match:
            raise ValueError(f"Invalid entry in ## {section} on line {index + 1}")
        mark, identifier, description, *command = match.groups()
        if identifier in identifiers:
            raise ValueError(f"Duplicate identifier {identifier} in ## {section}")
        identifiers.add(identifier)
        entry = {"id": identifier, "description": description, "checked": mark != " "}
        if command:
            entry["verify"] = command[0]
        entries.append((index, entry))
    if not entries:
        raise ValueError(f"## {section} must contain at least one entry")
    return entries


def parse(text):
    """Return sections and checklist entries with their line offsets."""
    lines = text.splitlines(keepends=True)
    if not lines or not re.fullmatch(r"# Plan: \S.*", lines[0].strip()):
        raise ValueError("Expected # Plan: <title> on the first line")

    sections = {}
    rows = None
    for index, raw in enumerate(lines[1:], start=1):
        heading = re.fullmatch(r"## (.+)", raw.rstrip())
        if heading:
            section = heading[1]
            if section in sections:
                raise ValueError(f"Duplicate section ## {section}")
            rows = sections[section] = []
        elif rows is not None and raw.strip():
            rows.append((index, raw.rstrip()))

    for section in _SECTIONS:
        if section not in sections:
            raise ValueError(f"Missing section ## {section}")
    if not sections["Goal"]:
        raise ValueError("## Goal must describe the goal")

    return {
        "goal": "\n".join(line.strip() for _, line in sections["Goal"]),
        "criteria": _checklist(sections["Acceptance criteria"], _CRITERION, "Acceptance criteria"),
        "steps": _checklist(sections["Steps"], _STEP, "Steps"),
    }


def _plan_path(root, slug):
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]+", slug):
        raise ValueError("Invalid plan slug. Expected [a-z0-9-]+")
    path = fablify_dir(root) / "plans" / f"{slug}.md"
    if path.resolve() != path:
        raise ValueError("Plan paths must not contain symlinks")
    return path


def _current(plan):
    return next((entry for _, entry in plan["steps"] if not entry["checked"]), None)


def _truncate(summary, limit):
    if len(summary) <= limit:
        return summary
    if limit == 0:
        return ""
    prefix = summary[:limit - 1]
    if prefix and not (prefix[-1].isspace() or summary[limit - 1].isspace()):
        words = prefix.rsplit(maxsplit=1)
        prefix = words[0] if len(words) == 2 else ""
    return prefix.rstrip() + "…"


def _summary(plan, limit):
    current = _current(plan)
    step = f'{current["id"]}: {current["description"]}' if current else "Done"
    criteria = "\n".join(f'- {entry["id"]}: {entry["description"]}' for _, entry in plan["criteria"])
    layout = "Goal: {}\nCurrent step: {}\nAcceptance criteria:\n{}"
    budget = limit - len(layout.format("", "", ""))
    if budget < 30:
        return _truncate(layout.format(plan["goal"], step, criteria), limit)

    # Keep both the goal and current step visible even when either is unusually long.
    goal = plan["goal"]
    primary_budget = budget - min(len(criteria), budget // 3)
    goal_limit = max(primary_budget // 2, primary_budget - len(step))
    goal = _truncate(goal, goal_limit) if len(goal) + len(step) > primary_budget else goal
    step = _truncate(step, primary_budget - len(goal))
    return layout.format(goal, step, _truncate(criteria, budget - len(goal) - len(step)))


def _dispatch(args):
    if args.command == "validate":
        parse(read_text(args.file))
        return {"status": "valid"}

    root = project_root(Path.cwd())
    active_path = state.state_dir(root) / "active-plan.json"
    if args.command == "activate":
        path = _plan_path(root, args.slug)
        with state.locked(active_path):
            parse(read_text(path))
            base_head = gitutil.head(root)
            if not base_head:
                raise ValueError("Activation requires a Git commit at HEAD")
            active = {
                "slug": args.slug,
                "base_head": base_head,
                "date": datetime.now(timezone.utc).isoformat(),
            }
            state.write_json(active_path, active)
        return active

    if args.command == "deactivate":
        if active_path.parent.exists():
            with state.locked(active_path):
                active_path.unlink(missing_ok=True)
        return {"status": "inactive"}

    if args.command == "check":
        with state.locked(active_path):
            path, text, plan = _active_plan(root, active_path)
            for index, entry in plan["steps"]:
                if entry["id"] == args.step:
                    if not entry["checked"]:
                        lines = text.splitlines(keepends=True)
                        lines[index] = lines[index].replace("- [ ]", "- [x]", 1)
                        state.write_text(path, "".join(lines))
                    return {"status": "checked", "id": args.step}
            raise ValueError(f"Unknown step {args.step}")

    _, _, plan = _active_plan(root, active_path)
    if args.command == "summary":
        return {"summary": _summary(plan, args.max_chars)}
    current = _current(plan)
    if current is None:
        return {"status": "done"}
    return {"status": "active", "step": {
        "id": current["id"], "description": current["description"], "verify": current["verify"],
    }}


def _active_plan(root, active_path):
    active = state.read_json(active_path)
    if active is None:
        raise ValueError("No active plan")
    if not isinstance(active, dict):
        raise ValueError("Invalid active plan state")
    path = _plan_path(root, active.get("slug"))
    text = read_text(path, newline="")
    return path, text, parse(text)


def _nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return number


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"status": "error", "error": message}))
        raise SystemExit(2)


def main(argv):
    """Run a plan subcommand and print its JSON result."""
    parser = _Parser(prog="fablify-run plan")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate").add_argument("file", type=Path)
    commands.add_parser("activate").add_argument("slug")
    commands.add_parser("current")
    commands.add_parser("check").add_argument("step")
    commands.add_parser("summary").add_argument("--max-chars", type=_nonnegative, required=True)
    commands.add_parser("deactivate")
    args = parser.parse_args(argv)
    try:
        result = _dispatch(args)
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"status": "error", "error": str(error)}))
        return 1
    print(json.dumps(result))
    return 0
