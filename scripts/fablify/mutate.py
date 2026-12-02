"""Run small mutations on the added lines of a Git diff."""

import argparse
import ast
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import random
import re
import shlex
import shutil
import tempfile
import time
import tokenize

from . import gitutil, globs, proc
from .config import load_config
from .paths import is_sensitive, project_root


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_PYTHON_OPS = {
    "==": ast.NotEq, "!=": ast.Eq, "<": ast.GtE, ">=": ast.Lt, ">": ast.LtE, "<=": ast.Gt,
    "and": ast.Or, "or": ast.And,
}
_JS_OPS = {
    "===": "!==", "!==": "===", "==": "!=", "!=": "==",
    "&&": "||", "||": "&&", "true": "false", "false": "true", "<": ">=", ">=": "<",
}
_JS_SUFFIXES = {".js", ".cjs", ".mjs", ".ts", ".cts", ".mts"}
_JS_TOKEN = re.compile(
    r'''(?P<space>\s+)|(?P<comment>//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z))'''
    r'''|"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*' '''
    r'''|[\w$]+|===|!==|=>|\?\.|\+\+|--|(?:&&|\|\||\?\?|>>>|>>|<<|\*\*)=?'''
    r'''|[=!<>+*/%&|^-]=|[^\s]''', re.VERBOSE,
)
_JS_REGEX = re.compile(r"/(?:\\[^\r\n]|\[(?:\\[^\r\n]|[^\]\\\r\n])*\]|[^/\\[\r\n])+/[\w$]*")
_JS_REGEX_PREFIX = set("([{=,:;!?&|+-*%~^<>") | {
    "=>", "return", "throw", "case", "yield", "void", "typeof", "delete",
    "&&", "||", "??", "==", "===", "!=", "!==", "<=", ">=", "else", "do",
}
_JS_CONTROL = {"if", "while", "for", "with", "switch", "catch"}


@dataclass(frozen=True)
class Edit:
    line: int
    start: int
    end: int
    replacement: str
    operator: str

    def apply(self, source):
        return source[:self.start] + self.replacement + source[self.end:]


class _Source:
    def __init__(self, text):
        self.text = text
        self.lines = text.split("\n")
        self.starts = [0]
        for line in self.lines[:-1]:
            self.starts.append(self.starts[-1] + len(line) + 1)

    def offset(self, position):
        line, column = position
        return self.starts[line - 1] + column

    def ast_offset(self, line, byte_column):
        column = len(self.lines[line - 1].encode("utf-8")[:byte_column].decode("utf-8"))
        return self.offset((line, column))


def modified_lines(patch):
    """Return one-based line numbers on the new side of zero-context hunks."""
    lines = set()
    for row in patch.split("\n"):
        match = _HUNK.match(row)
        if match:
            start, count = int(match[1]), int(match[2] or 1)
            lines.update(range(start, start + count))
    return lines


def _python_operator(token):
    # Unparse the operator with placeholder operands so the original operands
    # and their formatting can stay in place.
    operator = _PYTHON_OPS[token]()
    left = ast.Name("left", ast.Load())
    right = ast.Name("right", ast.Load())
    if isinstance(operator, ast.boolop):
        expression = ast.BoolOp(operator, [left, right])
    else:
        expression = ast.Compare(left, [operator], [right])
    return ast.unparse(expression).split()[1]


def _python_edits(source):
    tree = ast.parse(source.text)
    operators = [token for token in tokenize.generate_tokens(io.StringIO(source.text).readline)
                 if token.string in _PYTHON_OPS]
    positions = [source.offset(token.start) for token in operators]
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
        elif isinstance(node, ast.BoolOp):
            operands = node.values
        else:
            operands = []
        for left, right in zip(operands, operands[1:]):
            after_left = source.ast_offset(left.end_lineno, left.end_col_offset)
            before_right = source.ast_offset(right.lineno, right.col_offset)
            index = bisect_left(positions, after_left)
            if index < len(operators) and positions[index] < before_right:
                token = operators[index]
                replacement = _python_operator(token.string)
                yield Edit(token.start[0], positions[index], source.offset(token.end),
                           replacement, f"{token.string} -> {replacement}")

        if isinstance(node, ast.Constant) and type(node.value) is bool:
            replacement_node, operator = ast.Constant(not node.value), "invert_boolean"
        elif (isinstance(node, ast.Return) and node.value is not None
              and not (isinstance(node.value, ast.Constant) and node.value.value is None)):
            node = node.value
            replacement_node, operator = ast.Constant(None), "return_none"
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            replacement_node, operator = ast.Pass(), "call_to_pass"
        else:
            continue
        start = source.ast_offset(node.lineno, node.col_offset)
        end = source.ast_offset(node.end_lineno, node.end_col_offset)
        newlines = "".join(re.findall(r"\r?\n", source.text[start:end]))
        edit = Edit(node.lineno, start, end, ast.unparse(replacement_node) + newlines, operator)
        if newlines:
            try:
                ast.parse(edit.apply(source.text))
            except SyntaxError:
                continue
        yield edit


def _template_end(text, start):
    position = start + 1
    while position < len(text):
        if text[position] == "`":
            return position + 1
        if text[position] == "\\":
            position += 2
        elif text.startswith("${", position):
            position = next((end for value, _, end in _js_tokens(text, position + 2, True)
                             if value is None), len(text))
        else:
            position += 1
    return len(text)


def _js_tokens(text, position=0, interpolation=False):
    previous = ""
    parens = []
    braces = 0
    while position < len(text):
        match = _JS_TOKEN.match(text, position)
        value, end = match[0], match.end()
        if match.lastgroup in {"space", "comment"}:
            position = end
            continue
        if value == "`":
            value, end = "literal", _template_end(text, position)
        elif value == "/" and (not previous or previous in _JS_REGEX_PREFIX):
            regex = _JS_REGEX.match(text, position)
            if regex:
                value, end = "literal", regex.end()
        if interpolation and value == "}" and braces == 0:
            yield None, position, end
            return
        braces += (value == "{") - (value == "}")
        yield value, position, end
        if value == "(":
            parens.append(previous in _JS_CONTROL)
        previous = ";" if value == ")" and parens and parens.pop() else value
        position = end


def _js_return_end(tokens, index, line_end):
    closing = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    for token_index in range(index, len(tokens)):
        value, start, _ = tokens[token_index]
        if start >= line_end:
            break
        if value in pairs:
            closing.append(pairs[value])
        elif value in pairs.values():
            if not closing or closing.pop() != value:
                break
            if (not closing and tokens[index][0] == "(" and value == ")"
                    and token_index + 1 < len(tokens) and tokens[token_index + 1][0] == "{"):
                break
        elif value == ";" and not closing:
            return start
    return None


def _js_edits(source):
    tokens = list(_js_tokens(source.text))
    for index, (value, start, end) in enumerate(tokens):
        line = bisect_right(source.starts, start)
        if value in _JS_OPS:
            if value in {"true", "false"} and (
                (index and tokens[index - 1][0] in {".", "?.", "#"})
                or (index and tokens[index - 1][0] in {"{", ","}
                    and index + 1 < len(tokens) and tokens[index + 1][0] == ":")
            ):
                continue
            replacement = _JS_OPS[value]
            yield Edit(line, start, end, replacement, f"{value} -> {replacement}")
        elif value == "return" and index + 1 < len(tokens):
            if index and tokens[index - 1][0] in {".", "?."}:
                continue
            line_end = source.starts[line - 1] + len(source.lines[line - 1])
            first, expression, _ = tokens[index + 1]
            terminator = _js_return_end(tokens, index + 1, line_end)
            if first not in {";", ":"} and terminator is not None:
                if first == "undefined" and tokens[index + 2][1] == terminator:
                    continue
                # The expression can start immediately after the keyword, as in return(0).
                replacement = " undefined" if expression == end else "undefined"
                yield Edit(line, expression, terminator, replacement, "return_undefined")


def _candidates(root, base, files, cfg, remaining, git):
    for file in files:
        remaining()
        suffix = Path(file).suffix.lower()
        if suffix != ".py" and suffix not in _JS_SUFFIXES:
            continue
        if any(globs.match(file, pattern) for pattern in cfg["can_fail"]["test_globs"]):
            continue
        path = root / file
        if path.resolve() != path or is_sensitive(path) or not path.is_file():
            continue
        lines = modified_lines(git(gitutil.file_diff, root, base, file))
        if not lines:
            continue
        data = path.read_bytes()
        try:
            encoding = "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
            if suffix == ".py":
                encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
            source = _Source(data.decode(encoding))
            edits = _python_edits(source) if suffix == ".py" else _js_edits(source)
            edits = sorted({edit for edit in edits if all(
                line in lines for line in range(edit.line, bisect_right(source.starts, edit.end - 1) + 1)
            )},
                           key=lambda edit: (edit.start, edit.end, edit.operator))
        except (UnicodeError, SyntaxError, tokenize.TokenError):
            continue
        if edits:
            yield file, source.text, encoding, edits


def _select(candidates, limit):
    rng = random.Random(0)
    rng.shuffle(candidates)
    for _, _, _, edits in candidates:
        rng.shuffle(edits)
    for group in range(max((len(item[3]) for item in candidates), default=0)):
        for file, source, encoding, edits in candidates:
            if group < len(edits):
                yield file, source, encoding, edits[group]
                limit -= 1
                if limit == 0:
                    return


def _sync(root, worktree, head, remaining, git):
    for file in git(gitutil.deleted_files, root, head):
        remaining()
        destination = worktree / file
        if not is_sensitive(root / file) and destination.parent.resolve() == destination.parent:
            destination.unlink(missing_ok=True)
    for file in git(gitutil.changed_files, root, head):
        remaining()
        source, destination = root / file, worktree / file
        if source.resolve() != source or is_sensitive(source) or not source.is_file():
            continue
        if destination.parent.resolve() != destination.parent:
            raise OSError("Unable to copy through a symbolic link")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink():
            destination.unlink()
        elif destination.is_dir():
            shutil.rmtree(destination)
        shutil.copy2(source, destination)


def analyze(root, base, cfg, *, deadline=None):
    """Run the configured suite on isolated mutants and return a JSON-ready result."""
    budget_deadline = time.monotonic() + cfg["mutation"]["budget_s"]
    deadline = budget_deadline if deadline is None else min(deadline, budget_deadline)
    reports = []
    exhausted = False

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError
        return seconds

    def git(operation, *args):
        try:
            return operation(*args, timeout_s=remaining())
        except RuntimeError:
            remaining()
            raise

    root = Path(root).resolve()
    command = shlex.split(cfg.get("test_cmd") or "")
    try:
        if command:
            base = git(gitutil.resolve_commit, root, base)
            files = git(gitutil.changed_files, root, base)
            candidates = list(_candidates(root, base, files, cfg, remaining, git))
            remaining()
            if candidates:
                head = git(gitutil.resolve_commit, root, "HEAD")
                with tempfile.TemporaryDirectory(prefix="fablify-mutate-") as directory:
                    worktree = Path(directory).resolve()
                    added = False
                    try:
                        git(gitutil.worktree_add, root, worktree, head)
                        added = True
                        _sync(root, worktree, head, remaining, git)
                        for file, source, encoding, edit in _select(
                            candidates, cfg["mutation"]["max_mutants"],
                        ):
                            remaining()
                            path = worktree / file
                            if path.resolve() != path:
                                raise OSError("Unable to mutate through a symbolic link")
                            original = path.read_bytes()
                            path.write_bytes(edit.apply(source).encode(encoding))
                            try:
                                result = proc.run(command, cwd=worktree, timeout_s=remaining(),
                                                  env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                            finally:
                                if path.parent.resolve() != path.parent:
                                    raise OSError("Unable to restore through a symbolic link")
                                if path.is_symlink():
                                    path.unlink()
                                path.write_bytes(original)
                            if result.missing:
                                raise RuntimeError("Test command executable not found")
                            status = "timeout" if result.timed_out else (
                                "killed" if result.code else "survived"
                            )
                            reports.append({"file": file, "line": edit.line,
                                            "operator": edit.operator, "status": status})
                            if result.timed_out:
                                raise TimeoutError
                    finally:
                        try:
                            gitutil.worktree_remove(root, worktree)
                        except RuntimeError:
                            if added:
                                raise
    except TimeoutError:
        exhausted = True
    killed = sum(report["status"] == "killed" for report in reports)
    return {"mutants": reports, "score": f"{killed}/{len(reports)}",
            "budget_exhausted": exhausted}


def main(argv):
    """Print mutation results for the current project."""
    parser = argparse.ArgumentParser(prog="fablify-run mutate")
    parser.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    root = project_root(Path.cwd())
    cfg, _ = load_config(root)
    print(json.dumps(analyze(root, args.base, cfg)))
