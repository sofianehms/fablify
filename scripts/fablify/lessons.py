"""Read project lessons and summarize recorded failures."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import json
from os import PathLike
from pathlib import Path
import re
from typing import TypedDict

from . import journal
from .paths import fablify_dir, open_project_text, project_root


_ENTRY = re.compile(
    r"## L-[0-9]{3,} [^\n]+\n"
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
    for section in re.split(r"(?m)(?=^#{1,2} )", text):
        entry = section.strip()
        match = _ENTRY.fullmatch(entry)
        if match is None:
            continue
        try:
            recorded = date.fromisoformat(match[1])
        except ValueError:
            continue
        lessons.append(Lesson(entry, recorded, match[2]))
    return lessons


def _read(root: str | PathLike) -> list[Lesson]:
    try:
        with open_project_text(root, fablify_dir(root) / "lessons.md") as stream:
            return parse(stream.read())
    except FileNotFoundError:
        return []


def active(root: str | PathLike, max_chars: int) -> str:
    """Build the capped block from a contiguous newest-first prefix."""
    entries = sorted(
        (lesson for lesson in _read(root) if lesson.status == "active"),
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
    """List project lessons or print failure counts as JSON."""
    root = project_root(Path.cwd())
    if argv == ["list"]:
        print("\n\n".join(lesson.text for lesson in _read(root)))
    elif len(argv) == 3 and argv[:2] == ["failures", "--since"]:
        since = date.fromisoformat(argv[2])
        if since.isoformat() != argv[2]:
            raise ValueError("Expected YYYY-MM-DD")
        print(json.dumps(failures(root, since), sort_keys=True))
    else:
        raise ValueError("Usage: fablify-run lessons list | failures --since YYYY-MM-DD")
