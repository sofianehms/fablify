"""Find test claims and test invocations in recent transcript records."""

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
_COMMAND_SEPARATORS = {";", "&", "&&", "|", "||", "(", ")"}


def read_entries(path):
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
    for line in chunks[bool(start):]:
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


def claims_success(text):
    """Recognize common English and French test success claims."""
    return any(
        not _NEGATED_PREFIX.search(text[max(0, match.start() - 64):match.start()])
        for match in _SUCCESS.finditer(text)
    )


def _is_test_command(command):
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return False

    for index, word in enumerate(words):
        if index and words[index - 1] not in _COMMAND_SEPARATORS:
            continue
        program = Path(word).name
        args = words[index + 1:index + 3]
        if program in _TEST_PROGRAMS or (program, *args[:1]) in _TEST_COMMANDS:
            return True
        if re.fullmatch(r"python(?:3(?:\.\d+)?)?", program) and args in (
            ["-m", "pytest"], ["-m", "unittest"],
        ):
            return True
    return False


def has_test_evidence(entries):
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
