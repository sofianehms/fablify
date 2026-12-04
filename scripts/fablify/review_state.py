"""Validate reviewer output and manage review rounds."""

import argparse
from collections.abc import Iterable
from datetime import date
import json
from pathlib import Path
import re

from . import gitutil, plan, scope, state
from .config import load_config
from .paths import fablify_dir, project_root, read_text


_VERDICTS = ("approve", "changes_requested")
_SEVERITIES = ("blocking", "non_blocking", "followup")
_BLOCKING_CATEGORIES = ("behavior", "security", "data_loss", "untested")
_CATEGORIES = (*_BLOCKING_CATEGORIES, "criterion", "other")
_REQUIRED_TEXT = ("id", "file", "summary")
_OPTIONAL_TEXT = ("criterion", "regression_of")
_FINDING_FIELDS = {*_REQUIRED_TEXT, *_OPTIONAL_TEXT, "severity", "category", "line", "evidence"}
# Skip prose placeholders and headings before trying to decode containers.
_CONTAINER_START = re.compile(
    r"\{[A-Za-z]+(?:[ \t]+[A-Za-z]+)*\}"
    r"|\[[ \t]*[0-9]+(?:[ \t]+[A-Za-z]+)+[ \t]*(?:\]|(?=\r?\n|\Z))"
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


def _check_review(result):
    if (not isinstance(result, dict) or result.keys() != {"verdict", "findings"}
            or result["verdict"] not in _VERDICTS
            or not isinstance(result["findings"], list)):
        raise ValueError("Review output must contain a valid verdict and findings array")
    for index, finding in enumerate(result["findings"], start=1):
        _check_finding(finding, index)


def _verdict(findings):
    return "changes_requested" if any(
        finding["severity"] == "blocking" for finding in findings
    ) else "approve"


def _has_reference(finding, field):
    return bool((finding[field] or "").strip())


def validate(output_text: str, out_of_scope_files: Iterable[str]) -> tuple[dict, list[str]]:
    """Return normalized review output and severity warnings, or raise ValueError.

    output_text is a string containing the review JSON and any surrounding prose.
    out_of_scope_files is an iterable of file path strings matched against findings.
    """
    result = _first_object(output_text)
    _check_review(result)
    warnings = []
    out_of_scope = set(out_of_scope_files)
    for finding in result["findings"]:
        supports_blocking = finding["evidence"].strip() and (
            _has_reference(finding, "criterion") or _has_reference(finding, "regression_of")
            or finding["category"] in _BLOCKING_CATEGORIES
        )
        if finding["severity"] == "blocking" and not supports_blocking:
            finding["severity"] = "non_blocking"
            warnings.append(f"Finding {finding['id']} lacks evidence or a basis for blocking")
        if finding["file"] in out_of_scope and finding["severity"] != "followup":
            finding["severity"] = "followup"
            warnings.append(f"Finding {finding['id']} concerns an out-of-scope file")

    result["verdict"] = _verdict(result["findings"])
    return result, warnings


def _read_review(path, slug):
    try:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("expected a regular file")
        missing = object()
        review = state.read_json(path, missing)
        if review is missing:
            return {"slug": slug, "base": "", "phase": "review", "rounds": [], "status": "open"}
        if (not isinstance(review, dict)
                or review.keys() != {"slug", "base", "phase", "rounds", "status"}
                or review["slug"] != slug
                or not isinstance(review["base"], str)
                or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", review["base"])
                or review["phase"] not in ("review", "fixing", "fixed")
                or review["status"] not in ("open", "approved", "arbitrated")
                or not isinstance(review["rounds"], list)):
            raise ValueError("invalid review fields")
        rounds = review["rounds"]
        for number, entry in enumerate(rounds, start=1):
            if (not isinstance(entry, dict) or entry.keys() != {"n", "verdict", "findings"}
                    or type(entry["n"]) is not int or entry["n"] != number):
                raise ValueError("invalid review round")
            _check_review({key: entry[key] for key in ("verdict", "findings")})
            if entry["verdict"] != _verdict(entry["findings"]):
                raise ValueError("round verdict does not match findings")
        approved = bool(rounds and rounds[-1]["verdict"] == "approve")
        if ((review["status"] == "approved") != approved
                or any(entry["verdict"] == "approve" for entry in rounds[:-1])
                or (review["phase"] != "review" and (not rounds or approved))
                or (review["status"] == "arbitrated" and not rounds)):
            raise ValueError("inconsistent review transitions")
        return review
    except ValueError as error:
        raise ValueError(f"Corrupted review state at {path}: {error}") from error


def _next(review, max_rounds):
    if review["status"] != "open":
        return "done"
    if not review["rounds"]:
        return "review"
    if len(review["rounds"]) >= max_rounds:
        return "arbitrate"
    return "rereview" if review["phase"] == "fixed" else "fix"


def _review_base(root):
    current = plan.active_plan(root)
    base = current[0].get("base_head") if current else gitutil.head(root)
    if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", base):
        raise ValueError("Review requires a base commit")
    return base


def _record(root, review, output):
    result = json.loads(output) if output.lstrip().startswith("{") else json.loads(read_text(output))
    if isinstance(result, dict):
        result.pop("warnings", None)
    _check_review(result)
    findings = result["findings"]
    if review["rounds"]:
        for finding in findings:
            if finding["severity"] == "blocking" and not (
                _has_reference(finding, "regression_of") or _has_reference(finding, "criterion")
                or finding["category"] in ("security", "data_loss")
            ):
                finding["severity"] = "non_blocking"
    verdict = _verdict(findings)
    review["base"] = review["base"] or _review_base(root)
    review["rounds"].append({"n": len(review["rounds"]) + 1,
                             "verdict": verdict, "findings": findings})
    review["phase"] = "review"
    if verdict == "approve":
        review["status"] = "approved"


def _append_followups(root, slug, output):
    findings = json.loads(output)
    if not isinstance(findings, list):
        raise ValueError("Follow-ups must be a JSON array")
    entries = []
    today = date.today().isoformat()
    for finding in findings:
        if not isinstance(finding, dict) or not all(
            isinstance(finding.get(field), str) and finding[field].strip()
            for field in ("summary", "file")
        ):
            raise ValueError("Each follow-up requires a summary and file")
        summary, file = (" ".join(finding[field].splitlines()) for field in ("summary", "file"))
        entries.append(f"- {today} [{slug}] {summary} ({file})\n")
    if not entries:
        return
    path = fablify_dir(root) / "followups.md"
    with state.locked(path, blocking=True):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Follow-ups must be stored in a regular file")
        try:
            previous = read_text(path, newline="")
        except FileNotFoundError:
            previous = ""
        separator = "\n" if previous and not previous.endswith("\n") else ""
        state.write_text(path, previous + separator + "".join(entries), preserve_mode=True)


def _protocol(root, args, max_rounds):
    slug = args.slug
    if not re.fullmatch(r"[a-z0-9-]+", slug):
        raise ValueError("Invalid review slug")
    path = fablify_dir(root) / "review" / f"{slug}.json"
    command = args.command
    if command == "history":
        print(json.dumps(_read_review(path, slug)["rounds"]))
        return
    if command == "followups":
        _read_review(path, slug)
        _append_followups(root, slug, args.findings)
        return
    if command == "next":
        action = _next(_read_review(path, slug), max_rounds)
        if action != "fix":
            print(action)
            return
    with state.locked(path, blocking=True):
        review = _read_review(path, slug)
        action = _next(review, max_rounds)
        if command == "next":
            if action == "fix" and review["phase"] != "fixing":
                review["phase"] = "fixing"
                state.write_json(path, review)
            print(action)
            return
        if command == "record":
            if action not in ("review", "rereview"):
                raise ValueError(f"Cannot record a review while the next action is {action}")
            _record(root, review, args.output)
        elif command == "fixed":
            if review["status"] != "open" or review["phase"] != "fixing":
                raise ValueError("No review round is awaiting a fix")
            review["phase"] = "fixed"
        elif command == "arbitrated":
            if review["status"] == "arbitrated":
                return
            if action != "arbitrate":
                raise ValueError("No review round is awaiting arbitration")
            review["status"] = "arbitrated"
        state.write_json(path, review)


def main(argv):
    """Run a review protocol command from the current project."""
    parser = argparse.ArgumentParser(prog="fablify-run review_state")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("validate")
    command.add_argument("file", type=Path)
    command.add_argument("--out-of-scope", metavar="JSON")
    for name in ("record", "fixed", "arbitrated", "next", "history", "followups"):
        command = commands.add_parser(name)
        command.add_argument("slug")
        if name == "record":
            command.add_argument("output", help="validated JSON object or path to its file")
        elif name == "followups":
            command.add_argument("findings", help="JSON array of findings left aside")
    args = parser.parse_args(argv)
    try:
        if args.command != "validate":
            root = project_root(Path.cwd())
            cfg, _ = load_config(root)
            _protocol(root, args, cfg["review"]["max_rounds"])
            return 0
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
