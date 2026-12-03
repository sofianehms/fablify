"""Validate plans and track progress in the active plan."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from . import gitutil, state
from .paths import fablify_dir, open_project_text, project_root, read_text


_SECTIONS = ("Goal", "Acceptance criteria", "Out of scope", "Allowed files", "Steps")
_CRITERION = re.compile(r"- \[([ xX])\] (AC[0-9]+): (\S.*)")
_STEP = re.compile(r"- \[([ xX])\] (S[0-9]+): (\S.*?) \(verify: (\S.*)\)")


@dataclass(frozen=True)
class ChecklistEntry:
    """A checklist item and its zero-based line index."""

    line: int
    id: str
    description: str
    checked: bool


@dataclass(frozen=True)
class Step(ChecklistEntry):
    """A checklist item with a verification command."""

    verify: str


@dataclass(frozen=True)
class Plan:
    """The parsed goal, scope and checklists."""

    goal: str
    allowed_files: tuple[str, ...]
    criteria: tuple[ChecklistEntry, ...]
    steps: tuple[Step, ...]


def _checklist(rows, pattern, section, entry_type):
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
        entries.append(entry_type(index, identifier, description, mark != " ", *command))
    if not entries:
        raise ValueError(f"## {section} must contain at least one entry")
    return tuple(entries)


def parse(text: str) -> Plan:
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

    return Plan(
        goal="\n".join(line.strip() for _, line in sections["Goal"]),
        allowed_files=tuple(line.strip() for _, line in sections["Allowed files"]),
        criteria=_checklist(sections["Acceptance criteria"], _CRITERION, "Acceptance criteria", ChecklistEntry),
        steps=_checklist(sections["Steps"], _STEP, "Steps", Step),
    )


def _plan_path(root, slug):
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9-]+", slug):
        raise ValueError("Invalid plan slug. Expected [a-z0-9-]+")
    path = fablify_dir(root) / "plans" / f"{slug}.md"
    if path.resolve() != path:
        raise ValueError("Plan paths must not contain symlinks")
    return path


def current_step(plan: Plan) -> Step | None:
    """Return the first unchecked step."""
    return next((step for step in plan.steps if not step.checked), None)


def _truncate(value, limit):
    if len(value) <= limit:
        return value
    if limit == 0:
        return ""
    prefix = value[:limit - 1]
    if prefix and not (prefix[-1].isspace() or value[limit - 1].isspace()):
        words = prefix.rsplit(maxsplit=1)
        if len(words) == 2:
            prefix = words[0]
    return prefix.rstrip() + "…"


def _summary(plan: Plan, limit: int) -> str:
    current = current_step(plan)
    step_label = f"Current step: {current.id}: " if current else "Current step: "
    step = current.description if current else "Done"
    layout = "Goal: {}\n" + step_label + "{}"
    budget = limit - len(layout.format("", ""))
    if budget < 2:
        return _truncate(layout.format(plan.goal, step), limit)

    # Give each field enough space to use its share when the other is short.
    goal_limit = max(budget // 2, budget - len(step))
    goal = _truncate(plan.goal, goal_limit)
    step = _truncate(step, budget - len(goal))
    summary = layout.format(goal, step)

    heading = "\nAcceptance criteria:\n"
    criteria_budget = limit - len(summary) - len(heading)
    if criteria_budget > 0:
        criteria = "\n".join(f"- {entry.id}: {entry.description}" for entry in plan.criteria)
        summary += heading + _truncate(criteria, criteria_budget)
    return summary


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
            for entry in plan.steps:
                if entry.id == args.step:
                    if not entry.checked:
                        lines = text.splitlines(keepends=True)
                        lines[entry.line] = lines[entry.line].replace("- [ ]", "- [x]", 1)
                        state.write_text(path, "".join(lines), preserve_mode=True)
                    return {"status": "checked", "id": args.step}
            raise ValueError(f"Unknown step {args.step}")

    if args.command == "summary":
        summary = active_summary(root, args.max_chars)
        if summary is None:
            raise ValueError("No active plan")
        return {"summary": summary}
    _, _, plan = _active_plan(root, active_path)
    current = current_step(plan)
    if current is None:
        return {"status": "done"}
    return {"status": "active", "step": {
        "id": current.id, "description": current.description, "verify": current.verify,
    }}


def _active_plan(root, active_path):
    active = _active_state(root, active_path)
    if active is None:
        raise ValueError("No active plan")
    return _load_plan(root, active)


def _active_state(root, path):
    missing = object()
    active = state.read_project_json(root, path, missing)
    if active is missing:
        return None
    if not isinstance(active, dict):
        raise ValueError("Invalid active plan state")
    return active


def _load_plan(root, active):
    path = _plan_path(root, active.get("slug"))
    with open_project_text(root, path, newline="") as stream:
        text = stream.read()
    return path, text, parse(text)


def active_plan(root):
    """Return the active metadata and parsed plan, or None without a marker."""
    active = _active_state(root, state.state_dir(root) / "active-plan.json")
    if active is None:
        return None
    _, _, plan = _load_plan(root, active)
    return active, plan


def active_summary(root, max_chars):
    """Summarize the active plan within the given character budget."""
    current = active_plan(root)
    if current is None:
        return None
    return _summary(current[1], max_chars)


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
