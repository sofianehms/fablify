"""Resolve file references in added source text without reading targets."""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path
import re
from textwrap import dedent
from urllib.parse import unquote, urlsplit

from .paths import is_sensitive


_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json")
_JS_IMPORT = re.compile(
    r"""(?<![\w$.])(?:import\s*(?:\(\s*|(?:[\w$*,{}\s]*?(?<![\w$])from\s*)?)|require\s*\(\s*)"""
    r"""(?P<quote>['"])(?P<path>\.{1,2}/[^'"\r\n]+)(?P=quote)"""
    r"""|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"""
)
_MD_LINK = re.compile(r"""(?<!!)\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|([^\s)]+))""")


def _python_imports(text):
    source = dedent(text)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Edits can contain isolated statements from an incomplete block.
        for line in source.splitlines():
            line = line.lstrip()
            if re.match(r"(?:from|import)\s", line):
                try:
                    yield from _import_names(ast.parse(line))
                except SyntaxError:
                    continue
    else:
        yield from _import_names(tree)


def _import_names(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in node.names:
                yield name.name, 0
        elif isinstance(node, ast.ImportFrom):
            yield node.module or "", node.level


def _candidates(file_path, text, root):
    if file_path.suffix == ".py":
        for name, level in _python_imports(text):
            module = Path(*name.split(".")) if name else Path()
            if level:
                base = file_path.parent
                for _ in range(level - 1):
                    base = base.parent
                bases = (base,)
            else:
                bases = (root, file_path.parent, root / "src")
            candidates = []
            for base in bases:
                path = base / module
                if name:
                    candidates.append(path.with_suffix(".py"))
                candidates.append(path / "__init__.py")
            yield candidates, bool(level)
    elif file_path.suffix in _JS_EXTENSIONS[:-1]:
        for match in _JS_IMPORT.finditer(text):
            if match["path"]:
                path = file_path.parent / match["path"]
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
    def inspect(path):
        if is_sensitive(path):
            return True, False
        return False, path.is_file()

    for candidates, relative in _candidates(file_path, text, root):
        for path in candidates:
            sensitive, exists = inspect(path)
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
