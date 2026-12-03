"""Summarize project configuration and recorded progress."""

import argparse
import json
from pathlib import Path
import re

from . import lessons, plan, state
from .config import load_config_with_source
from .paths import fablify_dir, open_project_text, project_root


def _open_followups(root):
    try:
        with open_project_text(root, fablify_dir(root) / "followups.md") as stream:
            return sum(
                bool(re.match(r"^- (?:\[ \] |\d{4}-\d{2}-\d{2} \[)", line))
                for line in stream
            )
    except FileNotFoundError:
        return 0


def collect(root):
    """Return the current status without creating any project files."""
    config, warnings, source = load_config_with_source(root)
    try:
        gate = state.read_project_json(root, state.state_dir(root) / "gate.json", {})
        if not isinstance(gate, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, ValueError):
        warnings.append("Unable to read .fablify/state/gate.json")
        gate = {}
    try:
        active = plan.active_plan(root)
    except (OSError, ValueError):
        warnings.append("Unable to read the active plan")
        active = None
    step = plan.current_step(active[1]) if active else None
    recorded = lessons.read_lessons(root)
    return {
        "profile": config["profile"],
        "profile_source": source,
        "test_cmd": config["test_cmd"],
        "last_green": gate.get("last_green"),
        "last_red": gate.get("last_red"),
        "consecutive_blocks": gate.get("consecutive_blocks", 0),
        "active_plan": active[0]["slug"] if active else None,
        "current_step": {"id": step.id, "description": step.description} if step else None,
        "active_lessons": sum(lesson.status == "active" for lesson in recorded),
        "proposed_lessons": sum(lesson.status == "proposed" for lesson in recorded),
        "open_followups": _open_followups(root),
        "warnings": warnings,
    }


def _text(report):
    step = report["current_step"]
    fields = {
        "Profile": f'{report["profile"]} ({report["profile_source"]})',
        "Test command": report["test_cmd"],
        "Last green": report["last_green"],
        "Last red": report["last_red"],
        "Consecutive blocks": report["consecutive_blocks"],
        "Active plan": report["active_plan"],
        "Current step": f'{step["id"]} {step["description"]}' if step else None,
        "Active lessons": report["active_lessons"],
        "Proposed lessons": report["proposed_lessons"],
        "Open follow-ups": report["open_followups"],
        "Configuration warnings": "\n".join(report["warnings"]) or None,
    }
    return "\n".join(f"{label}: {value if value is not None else 'none'}"
                     for label, value in fields.items())


def main(argv):
    """Print project status as JSON or human-readable text."""
    parser = argparse.ArgumentParser(prog="fablify-run status")
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args(argv)
    report = collect(project_root(Path.cwd()))
    print(_text(report) if args.text else json.dumps(report))
