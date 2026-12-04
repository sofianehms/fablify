"""Check imports using project paths and Python syntax trees."""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path
import re
import sys

from . import paths, refs


PYTHON_39_STDLIB = frozenset("""
    __future__ _abc _aix_support _ast _asyncio _bisect _blake2 _bootlocale
    _bz2 _codecs _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp _codecs_kr
    _codecs_tw _collections _collections_abc _compat_pickle _compression
    _contextvars _crypt _csv _ctypes _curses _curses_panel _datetime _dbm
    _decimal _dummy_thread _elementtree _frozen_importlib
    _frozen_importlib_external _functools _gdbm _hashlib _heapq _imp _io
    _json _locale _lsprof _lzma _markupbase _md5 _msi _multibytecodec
    _multiprocessing _opcode _operator _osx_support _overlapped _peg_parser
    _pickle _posixshmem _posixsubprocess _py_abc _pydecimal _pyio _queue
    _random _scproxy _sha1 _sha256 _sha3 _sha512 _signal _sitebuiltins
    _socket _sqlite3 _sre _ssl _stat _statistics _string _strptime _struct
    _symtable _thread _threading_local _tkinter _tracemalloc _uuid _warnings
    _weakref _weakrefset _winapi _xxsubinterpreters _xxtestfuzz _zoneinfo
    abc aifc antigravity argparse array ast asynchat asyncio asyncore atexit
    audioop base64 bdb binascii binhex bisect builtins bz2 cProfile calendar
    cgi cgitb chunk cmath cmd code codecs codeop collections colorsys
    compileall concurrent configparser contextlib contextvars copy copyreg
    crypt csv ctypes curses dataclasses datetime dbm decimal difflib dis
    distutils doctest dummy_threading email encodings ensurepip enum errno
    faulthandler fcntl filecmp fileinput fnmatch formatter fractions ftplib
    functools gc genericpath getopt getpass gettext glob graphlib grp gzip
    hashlib heapq hmac html http idlelib imaplib imghdr imp importlib inspect
    io ipaddress itertools json keyword lib2to3 linecache locale logging
    lzma mailbox mailcap marshal math mimetypes mmap modulefinder msilib
    msvcrt multiprocessing netrc nis nntplib nt ntpath nturl2path numbers
    opcode operator optparse os ossaudiodev parser pathlib pdb pickle
    pickletools pipes pkgutil platform plistlib poplib posix posixpath pprint
    profile pstats pty pwd py_compile pyclbr pydoc pydoc_data pyexpat queue
    quopri random re readline reprlib resource rlcompleter runpy sched
    secrets select selectors shelve shlex shutil signal site smtpd smtplib
    sndhdr socket socketserver spwd sqlite3 sre_compile sre_constants sre_parse
    ssl stat statistics string stringprep struct subprocess sunau symbol
    symtable sys sysconfig syslog tabnanny tarfile telnetlib tempfile termios
    test textwrap this threading time timeit tkinter token tokenize trace
    traceback tracemalloc tty turtle turtledemo types typing unicodedata
    unittest urllib uu uuid venv warnings wave weakref webbrowser winreg
    winsound wsgiref xdrlib xml xmlrpc xxlimited xxsubtype zipapp zipfile
    zipimport zlib zoneinfo
""".split())
STDLIB = getattr(sys, "stdlib_module_names", PYTHON_39_STDLIB)

_NODE_BUILTINS = frozenset("""
    assert assert/strict async_hooks buffer child_process cluster console constants
    crypto dgram diagnostics_channel dns dns/promises domain events fs fs/promises
    http http2 https module net os path path/posix path/win32 perf_hooks process
    punycode querystring readline readline/promises repl stream stream/consumers
    stream/promises stream/web string_decoder sys timers timers/promises tls
    trace_events tty url util util/types v8 vm wasi worker_threads zlib
    _http_agent _http_client _http_common _http_incoming _http_outgoing _http_server
    _stream_duplex _stream_passthrough _stream_readable _stream_transform
    _stream_wrap _stream_writable _tls_common _tls_wrap
""".split())
_NODE_PREFIX_ONLY = {"sea", "sqlite", "test", "test/reporters"}
_DEPENDENCY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_TOML_SECTION = re.compile(r"(?m)^\s*\[([^\[\]\n]+)\][ \t]*(?:#.*)?$")
_TOML_ASSIGNMENT = re.compile(r"""(?m)^[ \t]*["']?([\w.-]+)["']?[ \t]*=[ \t]*""")
_TOML_TOKEN = re.compile(
    r'("""(?:\\[\s\S]|(?!""")[^\\])*"{3,5}'
    r'|"(?:\\[^\n]|[^"\\\n])*"'
    r"|'[^'\n]*')|#[^\n]*|([\[\]{}])|\n"
)
_TOML_LINE_CONTINUATION = re.compile(r"\\[ \t]*\r?\n[ \t\r\n]*|(\\[\s\S])")


def _normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _dependency_names(specifications):
    for specification in specifications:
        match = _DEPENDENCY.match(specification.lstrip())
        if match:
            yield _normalize(match[0])


def _toml_array_strings(text, start):
    """Return the strings inside arrays of the TOML value starting at ``start``."""
    stack = []
    strings = []
    for token in _TOML_TOKEN.finditer(text, start):
        if token[1]:
            if stack and stack[-1] == "[":
                quoted = token[1]
                width = 3 if quoted.startswith('"""') else 1
                value = quoted[width:-width]
                if width == 3:
                    # Preserve escaped pairs so an escaped backslash cannot start a continuation.
                    value = _TOML_LINE_CONTINUATION.sub(r"\1", value)
                strings.append(value)
        elif token[2] in ("[", "{"):
            stack.append(token[2])
        elif token[2]:
            if stack:
                stack.pop()
        if not stack and (token[2] or token[0] == "\n" or token[1]):
            break
    return strings


def _toml_dependencies(text):
    """Return the dependency names a pyproject declares, or None without declarations."""
    names = set()
    declared = False
    sections = list(_TOML_SECTION.finditer(text))
    for index, match in enumerate(sections):
        name = match[1].strip()
        end = sections[index + 1].start() if index + 1 < len(sections) else len(text)
        body = text[match.end():end]
        poetry = name.startswith("tool.poetry") and name.endswith(("dependencies", "dev-dependencies"))
        if name in {"project.optional-dependencies", "dependency-groups"} or poetry:
            declared = True
        for assignment in _TOML_ASSIGNMENT.finditer(body):
            key = assignment[1]
            if poetry:
                names.update(_dependency_names([key]))
            elif (name in {"project.optional-dependencies", "dependency-groups"}
                  or (name == "project" and key in {"dependencies", "optional-dependencies"})):
                declared = True
                names.update(_dependency_names(_toml_array_strings(body, assignment.end())))
    return names if declared else None


def _project_text(root, path):
    try:
        with paths.open_project_text(root, path) as stream:
            return stream.read()
    except (OSError, UnicodeError, ValueError):
        return None


def _declared_dependencies(root):
    names = set()
    manifest = _project_text(root, root / "pyproject.toml")
    manifest_names = None if manifest is None else _toml_dependencies(manifest)
    declared = manifest_names is not None
    if declared:
        names.update(manifest_names)
    for path in root.glob("requirements*.txt"):
        content = _project_text(root, path)
        if content is not None:
            declared = True
            names.update(_dependency_names(content.splitlines()))
    return names if declared else None


class _ModuleNames(ast.NodeVisitor):
    def __init__(self):
        self.names = set()

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit(self, node):
        if not isinstance(node, ast.expr) or isinstance(node, (ast.Name, ast.Tuple, ast.List, ast.Starred)):
            super().visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self.names.add(node.id)

    def visit_Import(self, node):
        self.names.update(alias.asname or alias.name.split(".", 1)[0] for alias in node.names)

    visit_ImportFrom = visit_Import

    def visit_Assign(self, node):
        self.generic_visit(node)
        self._exports(node.targets, node.value)

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        self._exports([node.target], node.value)

    visit_AugAssign = visit_AnnAssign

    def _exports(self, targets, value):
        if ("__all__" in {target.id for target in targets if isinstance(target, ast.Name)}
                and isinstance(value, (ast.List, ast.Tuple, ast.Set))):
            self.names.update(item.value for item in value.elts
                              if isinstance(item, ast.Constant) and isinstance(item.value, str))


def _module_names(root, path):
    text = _project_text(root, path)
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    visitor = _ModuleNames()
    visitor.visit(tree)
    return visitor.names


def _local_module(path, root, name, level):
    for candidate in refs.python_candidates(path, root, name, level):
        if candidate.is_file():
            return None if paths.is_sensitive(candidate) else candidate
    return None


def _is_submodule(module, name):
    if module.name != "__init__.py":
        return False
    package = module.parent
    return (package / f"{name}.py").is_file() or (package / name).is_dir()


def _python_search_folders(root):
    environments = [root / name for name in (".venv", "venv") if (root / name).is_dir()]
    folders = [root, root / "src"]
    for environment in environments:
        folders.extend(folder for folder in (environment / "lib").glob("python*/site-packages")
                       if folder.is_dir())
    return folders, bool(environments)


def _installed_names(folders):
    names = set()
    distributions = set()
    for folder in folders:
        try:
            for entry in folder.iterdir():
                name = entry.name
                if name.endswith(".dist-info") and "-" in name and entry.is_dir():
                    distribution, _, _ = name.removesuffix(".dist-info").rpartition("-")
                    distributions.add(_normalize(distribution))
                elif entry.is_dir():
                    names.add(name)
                elif entry.suffix == ".py" and entry.is_file():
                    names.add(entry.stem)
                elif entry.suffix in {".so", ".pyd"} and "." in entry.stem and entry.is_file():
                    names.add(name.split(".", 1)[0])
        except OSError:
            continue
    return names, distributions


def _python_findings(path, text, root):
    local_module = lru_cache(maxsize=None)(_local_module)
    module_names = lru_cache(maxsize=None)(_module_names)

    @lru_cache(maxsize=None)
    def package_status():
        folders, has_environment = _python_search_folders(root)
        installed, distributions = _installed_names(folders)
        return installed, distributions, has_environment, (
            None if has_environment else _declared_dependencies(root)
        )

    def missing_package(top):
        if top in STDLIB:
            return False
        installed, distributions, has_environment, declared = package_status()
        if top in installed or (not has_environment and declared is None):
            return False
        normalized = _normalize(top)
        return normalized not in distributions and (has_environment or normalized not in declared)

    for node in refs.python_import_nodes(text):
        if isinstance(node, ast.ImportFrom):
            imports = (node.module or "",)
            level = node.level
        else:
            imports = (alias.name for alias in node.names)
            level = 0
        for name in imports:
            top = name.split(".", 1)[0]
            if isinstance(node, ast.Import) and not missing_package(top):
                continue
            module = local_module(path, root, name, level)
            if module is not None and module.is_relative_to(root) and isinstance(node, ast.ImportFrom):
                names = module_names(root, module)
                if names is not None:
                    for alias in node.names:
                        if (alias.name != "*" and alias.name not in names
                                and not _is_submodule(module, alias.name)):
                            reference = f"{module.relative_to(root)}:{alias.name}"
                            yield reference, "symbol not found (invented?)"
            elif not level and module is None and missing_package(top):
                yield top, "Python package not installed?"


_JS_PACKAGE = re.compile(r"(?:@[\w.-]+/)?[\w.-]+(?=/|$)")


def _js_findings(path, text, root):
    folders = [parent / "node_modules" for parent in path.parents
               if parent.is_relative_to(root)]

    @lru_cache(maxsize=None)
    def installed(package):
        return any((folder / package).is_dir() for folder in folders)

    for name in refs.js_import_paths(text):
        if name.startswith(("./", "../", "/", "#")) or "://" in name:
            continue
        if name.startswith("node:"):
            if name[5:] not in _NODE_BUILTINS | _NODE_PREFIX_ONLY:
                yield name, "Node module not found (invented?)"
            continue
        if name in _NODE_BUILTINS:
            continue
        match = _JS_PACKAGE.match(name)
        if match and not installed(match[0]):
            yield match[0], "package not found (invented?)"


def import_findings(file_path, text, root):
    """Yield (reference, reason) pairs for statically missing symbols or packages."""
    root = Path(root).resolve()
    path = root / file_path
    if not path.is_relative_to(root):
        return
    if path.suffix == ".py":
        yield from _python_findings(path, text, root)
    elif path.suffix in refs.JS_SOURCE_EXTENSIONS:
        yield from _js_findings(path, text, root)
