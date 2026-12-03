"""Find test claims and test invocations in recent transcript records."""

from __future__ import annotations

from collections.abc import Sequence
import json
import os
from pathlib import Path
import re
import shlex
import stat


TAIL_LIMIT = 2 * 1024 * 1024
_SUCCESS = re.compile(
    r"\b(?:(?:all\s+)?tests?\s+(?:(?:have|has)\s+)?pass(?:es|ed)?"
    r"|all\s+green|everything\s+passes"
    r"|(?:tous\s+)?les\s+tests\s+(?:passent|ont\s+réussi))\b",
    re.IGNORECASE,
)
_NEGATED_PREFIX = re.compile(
    r"\b(?:not|never|pas|jamais)\s+(?:(?:quite|encore|tous)\s+)?$"
    r"|\b(?:not\s+true\s+that|faux\s+que)\s+$",
    re.IGNORECASE,
)
_TEST_PROGRAMS = {"pytest", "unittest", "jest", "tox"}
_TEST_COMMANDS = {
    ("npm", "test"), ("npx", "vitest"), ("go", "test"),
    ("cargo", "test"), ("make", "test"),
}
_SHELL_TOKEN = re.compile(
    r"""(?P<comment>\#[^\n]*)|(?P<space>[ \t]+|\\\n)"""
    r"""|(?P<word>(?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[<>]&|&>|[^\s'"\\;&|()])+)"""
    r"""|(?P<separator>[;&|()\n])""",
    re.DOTALL,
)
_ASSIGNMENT = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*\+?=")


def read_entries(path: str | os.PathLike[str]) -> list[dict]:
    """Return recognized content blocks from the last two MiB of JSON Lines."""
    try:
        # Nonblocking open lets us reject pipes without waiting for a writer.
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return []
            start = max(0, info.st_size - TAIL_LIMIT)
            stream.seek(start)
            chunks = stream.read(TAIL_LIMIT).split(b"\n")
    except (OSError, ValueError, TypeError):
        return []

    entries = []
    # The first line may already be a complete record at the cutoff.
    for line in chunks:
        try:
            record = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            continue
        if not isinstance(record, dict) or record.get("type") != "assistant":
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue

        text = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                text.append(block["text"])
            elif block.get("type") == "tool_use":
                entries.append(block)
        if text:
            entries.append({"type": "text", "text": "\n".join(text)})
    return entries


def claims_success(text: str) -> bool:
    """Recognize common English and French test success claims."""
    return any(
        not _NEGATED_PREFIX.search(text[max(0, match.start() - 64):match.start()])
        for match in _SUCCESS.finditer(text)
    )


def _is_test_invocation(words: list[str]) -> bool:
    if not words:
        return False
    program = Path(words[0]).name
    args = words[1:3]
    return (
        program in _TEST_PROGRAMS
        or (program, *args[:1]) in _TEST_COMMANDS
        or (
            re.fullmatch(r"python(?:3(?:\.\d+)?)?", program) is not None
            and args in (["-m", "pytest"], ["-m", "unittest"])
        )
    )


def _is_test_command(command: str) -> bool:
    """Scan command segments while retaining quotes on separators and assignments."""
    words = []
    found = False
    offset = 0
    while offset < len(command):
        token = _SHELL_TOKEN.match(command, offset)
        if token is None:
            return False
        offset = token.end()
        if token.lastgroup == "separator":
            found = found or _is_test_invocation(words)
            words.clear()
        elif token.lastgroup == "word":
            raw = token.group()
            if not words and _ASSIGNMENT.match(raw):
                continue
            words.extend(shlex.split(raw))
    return found or _is_test_invocation(words)


def has_test_evidence(entries: Sequence[dict]) -> bool:
    """Look for a test invocation after the most recent recorded edit."""
    for entry in reversed(entries):
        if entry.get("type") != "tool_use":
            continue
        name = entry.get("name")
        if name in ("Edit", "Write", "MultiEdit"):
            return False
        inputs = entry.get("input")
        if name == "Bash" and isinstance(inputs, dict):
            command = inputs.get("command")
            if isinstance(command, str) and _is_test_command(command):
                return True
    return False
