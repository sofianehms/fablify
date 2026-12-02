"""Load the working discipline into each session."""

import os
from pathlib import Path

from . import lessons
from .config import load_config
from .frontmatter import parse_frontmatter
from .hookio import log_error, run_hook
from .paths import project_root
from .plan import active_summary


CORE_PATH = Path(__file__).resolve().parents[2] / "skills/discipline/SKILL.md"

_ANCHOR_HEADING = "Active plan\n"
_ANCHOR_LIMIT = 1200


def handle(event):
    """Build the session context and surface configuration warnings."""
    root = project_root(event.get("cwd") or os.getcwd())
    config, warnings = load_config(root)
    _, core = parse_frontmatter(CORE_PATH.read_text(encoding="utf-8"))

    context_sections = [core]
    try:
        block = lessons.active(root, config["lessons"]["max_chars"])
    except (OSError, ValueError, RuntimeError) as error:
        log_error("session_start", error, root)
    else:
        if block:
            context_sections.append(block)

    if event.get("source") in ("compact", "resume"):
        try:
            summary = active_summary(root, _ANCHOR_LIMIT - len(_ANCHOR_HEADING))
        except (OSError, ValueError, RuntimeError) as error:
            log_error("session_start", error, root)
        else:
            if summary is not None:
                context_sections.append(_ANCHOR_HEADING + summary)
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
