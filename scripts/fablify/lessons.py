"""Manage project lessons and summarize recorded failures."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
from os import PathLike
from pathlib import Path
import re
from typing import TypedDict

from . import journal, state
from .paths import fablify_dir, open_project_text, project_root


_LINE_START = r"(?:\A|(?<=[\r\n]))"
_HEADING = re.compile(_LINE_START + r"(?=#{1,2} )")
_IDENTIFIER = re.compile(_LINE_START + r"## L-([0-9]{3,})(?=\s|$)")
_NEWLINE = re.compile(r"\r\n|\n|\r")
_ENTRY = re.compile(
    r"## (L-[0-9]{3,}) [^\n]+\n"
    r"- Trigger: [^\n]+\n"
    r"- Origin: [^\n]+\n"
    r"- Date: ([0-9]{4}-[0-9]{2}-[0-9]{2})\n"
    r"- Status: (proposed|active|retired)"
)


@dataclass(frozen=True)
class Lesson:
    text: str
    date: date
    status: str


class FailureCounts(TypedDict):
    count: int
    paths: dict[str, int]


def parse(text: str) -> list[Lesson]:
    """Return well-formed lessons, skipping malformed sections."""
    lessons = []
    for section in _HEADING.split(text):
        entry = _NEWLINE.sub("\n", section.strip())
        match = _ENTRY.fullmatch(entry)
        if match is None:
            continue
        try:
            recorded = date.fromisoformat(match[2])
        except ValueError:
            continue
        lessons.append(Lesson(entry, recorded, match[3]))
    return lessons


def _read_text(root: str | PathLike) -> str:
    try:
        with open_project_text(root, fablify_dir(root) / "lessons.md", newline="") as stream:
            return stream.read()
    except FileNotFoundError:
        return ""


def read_lessons(root: str | PathLike) -> list[Lesson]:
    """Read the well-formed lessons recorded for the project."""
    return parse(_read_text(root))


def _field(value: str) -> str:
    if not value.strip() or value.splitlines() != [value] or "\0" in value:
        raise argparse.ArgumentTypeError("Expected a nonempty single line")
    return value.strip()


def _add(text: str, rule: str, trigger: str, origin: str) -> tuple[str, str]:
    if len(rule) > 120:
        raise ValueError("Rule must be at most 120 characters")
    number = max((int(match[1]) for match in _IDENTIFIER.finditer(text)), default=0) + 1
    identifier = f"L-{number:03}"
    first_break = _NEWLINE.search(text)
    newline = first_break[0] if first_break else "\n"
    recorded = datetime.now(timezone.utc).date().isoformat()
    entry = newline.join((
        f"## {identifier} {rule}", f"- Trigger: {trigger}", f"- Origin: {origin}",
        f"- Date: {recorded}", "- Status: proposed",
    ))
    if not text:
        text = "# Project lessons"
    for _ in range(2):
        if text.endswith(newline * 2):
            break
        text += newline
    return text + entry + newline, identifier


def _set_status(text: str, identifier: str, status: str) -> str:
    sections = _HEADING.split(text)
    if sum(f"L-{match[1]}" == identifier for match in _IDENTIFIER.finditer(text)) > 1:
        raise ValueError(f"Duplicate lesson identifier {identifier}")
    for index, section in enumerate(sections):
        trimmed = section.rstrip()
        match = _ENTRY.fullmatch(_NEWLINE.sub("\n", trimmed))
        if match is None or match[1] != identifier:
            continue
        date.fromisoformat(match[2])
        current = match[3]
        if status == "active" and current == "retired":
            raise ValueError(f"Cannot activate retired lesson {identifier}")
        end = len(trimmed)
        sections[index] = section[:end - len(current)] + status + section[end:]
        return "".join(sections)
    raise ValueError(f"Unknown or malformed lesson {identifier}")


def active(root: str | PathLike, max_chars: int) -> str:
    """Build the capped block from a contiguous newest-first prefix."""
    entries = sorted(
        (lesson for lesson in read_lessons(root) if lesson.status == "active"),
        key=lambda lesson: lesson.date, reverse=True,
    )
    sections = ["Project lessons"]
    used = len(sections[0])
    for lesson in entries:
        used += 2 + len(lesson.text)
        if used > max_chars:
            break
        sections.append(lesson.text)
    return "\n\n".join(sections) if len(sections) > 1 else ""


def failures(root: str | PathLike, since: date) -> dict[str, FailureCounts]:
    """Count events by kind and identifiers within each kind since a UTC date."""
    path = journal.journal_path(root)
    totals = Counter()
    paths = defaultdict(Counter)
    try:
        with open_project_text(root, path, errors="replace") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                    kind = entry["kind"]
                    detail = entry["detail"]
                    recorded = date.fromisoformat(entry["date"])
                    if recorded < since or kind not in journal.KINDS or not journal.valid_detail(detail):
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                totals[kind] += 1
                paths[kind].update(set(detail))
    except FileNotFoundError:
        pass
    return {
        kind: {"count": count, "paths": dict(paths[kind])}
        for kind, count in totals.items()
    }


def main(argv: list[str]) -> None:
    """Run a project lesson command."""
    parser = argparse.ArgumentParser(prog="fablify-run lessons")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    commands.add_parser("failures").add_argument("--since", required=True)
    add = commands.add_parser("add")
    for field in ("rule", "trigger", "origin"):
        add.add_argument(f"--{field}", required=True, type=_field)
    commands.add_parser("activate").add_argument("identifier")
    commands.add_parser("retire").add_argument("identifier")
    args = parser.parse_args(argv)
    root = project_root(Path.cwd())
    if args.command == "list":
        print("\n\n".join(lesson.text for lesson in read_lessons(root)))
    elif args.command == "failures":
        since = date.fromisoformat(args.since)
        if since.isoformat() != args.since:
            raise ValueError("Expected YYYY-MM-DD")
        print(json.dumps(failures(root, since), sort_keys=True))
    else:
        path = fablify_dir(root) / "lessons.md"
        try:
            with state.locked(state.state_dir(root) / path.name, blocking=True):
                original = _read_text(root)
                if args.command == "add":
                    updated, identifier = _add(original, args.rule, args.trigger, args.origin)
                else:
                    identifier = args.identifier
                    status = "active" if args.command == "activate" else "retired"
                    updated = _set_status(original, identifier, status)
                if updated != original:
                    state.write_text(path, updated, preserve_mode=True)
        except (OSError, ValueError) as error:
            parser.exit(1, f"{error}\n")
        print(identifier)
