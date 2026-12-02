"""Find changes outside the active plan's allowed paths."""

import json
from pathlib import Path
import re

from . import gitutil, globs, journal, plan
from .config import load_config
from .paths import project_root


def out_of_scope(root, cfg) -> list[str]:
    """Return changed paths outside the active plan and configured allowances."""
    settings = cfg["scope"]
    if not settings["from_plan"]:
        return []
    try:
        current = plan.active_plan(root)
    except FileNotFoundError:
        return []
    if current is None:
        return []

    active, parsed = current
    base = active.get("base_head")
    if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", base):
        raise ValueError("Invalid active plan base commit")
    allowed = (*parsed.allowed_files, *settings["extra_allow"], ".fablify/**")
    return [
        path for path in gitutil.changed_files(root, base)
        if not any(globs.match(path, pattern) for pattern in allowed)
    ]


def record_findings(root, files):
    """Journal the paths reported by a scope check."""
    if files:
        journal.record(root, "out_of_scope", files)


def main(argv):
    """Print scope findings as JSON."""
    if argv in (["check", "-h"], ["check", "--help"]):
        print("usage: fablify-run scope check\n\nList changed paths outside the active plan.")
        return
    if argv != ["check"]:
        raise ValueError("Usage: fablify-run scope check")
    root = project_root(Path.cwd())
    cfg, _ = load_config(root)
    files = out_of_scope(root, cfg)
    record_findings(root, files)
    print(json.dumps({"out_of_scope": files}))
