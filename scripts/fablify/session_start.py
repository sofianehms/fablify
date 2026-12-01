"""Load the working discipline into each session."""

import os
from pathlib import Path

from .config import load_config
from .frontmatter import parse_frontmatter
from .hookio import run_hook
from .paths import project_root


CORE_PATH = Path(__file__).resolve().parents[2] / "skills/discipline/SKILL.md"


def handle(event):
    """Build the session context and surface configuration warnings."""
    root = project_root(event.get("cwd") or os.getcwd())
    _, warnings = load_config(root)
    _, core = parse_frontmatter(CORE_PATH.read_text(encoding="utf-8"))

    # Append lessons and the plan anchor here when those features are available.
    context_sections = [core]
    response = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n".join(context_sections),
        },
    }
    if warnings:
        response["systemMessage"] = "Fablify: " + "\n".join(warnings)
    return response


def main(argv):
    return run_hook("session_start", handle)
