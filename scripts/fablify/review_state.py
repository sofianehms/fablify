"""Validate reviewer output and enforce finding severity rules."""

import argparse
from collections.abc import Iterable
import json
from pathlib import Path
import re

from . import scope
from .config import load_config
from .paths import project_root, read_text


_VERDICTS = ("approve", "changes_requested")
_SEVERITIES = ("blocking", "non_blocking", "followup")
_BLOCKING_CATEGORIES = ("behavior", "security", "data_loss", "untested")
_CATEGORIES = (*_BLOCKING_CATEGORIES, "criterion", "other")
_REQUIRED_TEXT = ("id", "file", "summary")
_OPTIONAL_TEXT = ("criterion", "regression_of")
_FINDING_FIELDS = {*_REQUIRED_TEXT, *_OPTIONAL_TEXT, "severity", "category", "line", "evidence"}
# Placeholders such as ``{file name}`` and brackets that do not open a JSON
# value (``[Review summary]``) are prose; only real containers are decoded.
_CONTAINER_START = re.compile(
    r"\{[A-Za-z]+(?:[ \t]+[A-Za-z]+)*\}"
    r"|(?P<start>\{|\[(?=\s*(?:[\[\]{\"\-\d]|true\b|false\b|null\b)))"
)


def _first_object(output_text):
    """Return the first top-level JSON object in the output.

    Prose brackets are skipped by the pattern. A container that fails to
    decode is truncated or malformed and is rejected, so values nested in
    it can never surface as an approval. A complete array (a ``[1]``
    reference, for example) is skipped whole, never searched inside.
    """
    decoder = json.JSONDecoder()
    position = 0
    while match := _CONTAINER_START.search(output_text, position):
        position = match.end()
        if match["start"] is None:
            continue
        try:
            result, position = decoder.raw_decode(output_text, match.start())
        except json.JSONDecodeError as error:
            raise ValueError("Review output contains no readable JSON object") from error
        if isinstance(result, dict):
            return result
    raise ValueError("Review output contains no readable JSON object")


def _check_finding(finding, index):
    label = f"Finding {index}"
    if not isinstance(finding, dict) or finding.keys() != _FINDING_FIELDS:
        raise ValueError(f"{label} must contain the specified finding fields")
    for field in _REQUIRED_TEXT:
        if not isinstance(finding[field], str) or not finding[field].strip():
            raise ValueError(f"{label} {field} must be a non-empty string")
    for field in _OPTIONAL_TEXT:
        if finding[field] is not None and not isinstance(finding[field], str):
            raise ValueError(f"{label} {field} must be a string or null")
    if finding["severity"] not in _SEVERITIES:
        raise ValueError(f"{label} has an invalid severity")
    if finding["category"] not in _CATEGORIES:
        raise ValueError(f"{label} has an invalid category")
    line = finding["line"]
    if line is not None and (type(line) is not int or line < 1):
        raise ValueError(f"{label} line must be a positive integer or null")
    if not isinstance(finding["evidence"], str):
        raise ValueError(f"{label} evidence must be a string")


def validate(output_text: str, out_of_scope_files: Iterable[str]) -> tuple[dict, list[str]]:
    """Return normalized review output and severity warnings, or raise ValueError."""
    result = _first_object(output_text)
    if (result.keys() != {"verdict", "findings"}
            or result["verdict"] not in _VERDICTS
            or not isinstance(result["findings"], list)):
        raise ValueError("Review output must contain a valid verdict and findings array")

    warnings = []
    out_of_scope = set(out_of_scope_files)
    for index, finding in enumerate(result["findings"], start=1):
        _check_finding(finding, index)
        supports_blocking = finding["evidence"].strip() and (
            (finding["criterion"] or "").strip() or finding["category"] in _BLOCKING_CATEGORIES
        )
        if finding["severity"] == "blocking" and not supports_blocking:
            finding["severity"] = "non_blocking"
            warnings.append(f"Finding {finding['id']} lacks evidence or a basis for blocking")
        if finding["file"] in out_of_scope and finding["severity"] != "followup":
            finding["severity"] = "followup"
            warnings.append(f"Finding {finding['id']} concerns an out-of-scope file")

    result["verdict"] = "changes_requested" if any(
        finding["severity"] == "blocking" for finding in result["findings"]
    ) else "approve"
    return result, warnings


def main(argv):
    """Validate a review file and print its normalized output and warnings."""
    parser = argparse.ArgumentParser(prog="fablify-run review_state")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("validate")
    command.add_argument("file", type=Path)
    command.add_argument("--out-of-scope", metavar="JSON")
    args = parser.parse_args(argv)
    try:
        if args.out_of_scope is None:
            root = project_root(Path.cwd())
            cfg, _ = load_config(root)
            out_of_scope = scope.out_of_scope(root, cfg)
        else:
            out_of_scope = json.loads(args.out_of_scope)
            if not isinstance(out_of_scope, list) or not all(
                isinstance(path, str) for path in out_of_scope
            ):
                raise ValueError("--out-of-scope must be a JSON array of paths")
        result, warnings = validate(read_text(args.file), out_of_scope)
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"status": "error", "error": str(error)}))
        return 1
    print(json.dumps({**result, "warnings": warnings}))
    return 0
