"""Resolve file references in added source text without reading targets."""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path
import re
from textwrap import dedent
from urllib.parse import unquote, urlsplit

from .paths import is_sensitive


JS_SOURCE_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
_JS_EXTENSIONS = (*JS_SOURCE_EXTENSIONS, ".json")
_JS_IMPORT = re.compile(
    r"""(?<![\w$.])(?:import\s*(?:\(\s*|(?:(?:[\w$*,{}\s]|/\*[\s\S]*?\*/|//[^\n]*)*?(?<![\w$])from\s*)?)|require\s*\(\s*)"""
    r"""(?P<quote>['"])(?P<path>[^'"\r\n]+)(?P=quote)"""
    r"""|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"""
)
_MD_LINK = re.compile(r"""(?<!!)\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|([^\s)]+))""")


def python_import_nodes(text):
    source = dedent(text)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Edits can contain isolated statements from an incomplete block.
        for line in source.splitlines():
            line = line.lstrip()
            if re.match(r"(?:from|import)\s", line):
                try:
                    yield from _import_nodes(ast.parse(line))
                except SyntaxError:
                    continue
    else:
        yield from _import_nodes(tree)


def _import_nodes(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node


def python_candidates(file_path, root, name, level):
    module = name.replace(".", "/")
    if level:
        base = file_path.parent
        for _ in range(level - 1):
            base = base.parent
        bases = (base,)
    else:
        bases = (root, file_path.parent, root / "src")
    for base in bases:
        if name:
            yield base / f"{module}.py"
            yield base / f"{module}/__init__.py"
        else:
            yield base / "__init__.py"


def js_import_paths(text):
    for match in _JS_IMPORT.finditer(text):
        if match["path"]:
            yield match["path"]


def _candidates(file_path, text, root):
    if file_path.suffix == ".py":
        for node in python_import_nodes(text):
            if isinstance(node, ast.ImportFrom):
                candidates = python_candidates(file_path, root, node.module or "", node.level)
                yield list(candidates), bool(node.level)
            else:
                for alias in node.names:
                    yield list(python_candidates(file_path, root, alias.name, 0)), False
    elif file_path.suffix in JS_SOURCE_EXTENSIONS:
        for name in js_import_paths(text):
            if name.startswith(("./", "../")):
                path = file_path.parent / name
                candidates = [path]
                candidates.extend(Path(f"{path}{ext}") for ext in _JS_EXTENSIONS)
                candidates.extend(path / f"index{ext}" for ext in _JS_EXTENSIONS)
                yield candidates, True
    elif file_path.suffix.lower() in {".md", ".markdown"}:
        for match in _MD_LINK.finditer(text):
            try:
                link = urlsplit(match[1] or match[2])
            except ValueError:
                continue
            path = unquote(link.path)
            if path and not (link.scheme or link.netloc or path.startswith("/")):
                yield [file_path.parent / path], True


def local_refs(file_path, text, root):
    """Yield distinct (absolute path, exists) pairs for local references."""
    root = Path(root).resolve()
    file_path = root / file_path
    seen = set()

    @lru_cache(maxsize=None)
    def inspect(path, relative):
        exists = path.is_file()
        if (relative or exists) and is_sensitive(path):
            return True, False
        return False, exists

    for candidates, relative in _candidates(file_path, text, root):
        for path in candidates:
            sensitive, exists = inspect(path, relative)
            if sensitive:
                break
            if exists:
                reference = path.resolve(), True
                break
        else:
            if not relative:
                continue
            reference = candidates[0].resolve(), False
        if not sensitive and reference not in seen:
            seen.add(reference)
            yield reference
